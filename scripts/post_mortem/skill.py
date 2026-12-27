"""Question 1: each book against its benchmark and against its coin flip.

Prints one JSON object. For each of the ten books, over the committed record up
to the cut-off:

- the return in the book's own currency, from its starting capital;
- its lead over the benchmark **as published**, and over the same benchmark
  **converted into the book's currency**. Four euro books are measured against
  dollar-quoted funds (VGK, URTH) whose published series is never converted, so
  their published lead carries the euro/dollar move;
- its lead over its coin flip;
- the lead's uncertainty on blocks of five valuation points (``power.py``'s
  blocks): a 95% interval, a t statistic, and ``visible_pp``, the smallest true
  lead this window would have shown 80% of the time at 95% one-sided
  confidence;
- ``market_adjusted``: the same, once the part of each block that the book's
  usual exposure to its benchmark explains (a least-squares slope) is set
  aside. It is a finer ruler for a book that barely follows its benchmark;
- how much of the lead comes from holding cash while the benchmark moved, using
  the day-by-day exposure method of ``scripts/gate_c_outcome.py``;
- the same comparison before and after 2026-09-23 and 2026-10-12.

Ten books are ten chances of a lucky one, so the largest t statistic is read
against a sign-flip null: each block's sign is flipped at random for the whole
desk at once, which keeps the books' correlation, and ``familywise_p`` is the
share of flips whose largest t, of either sign, is at least as large.

    .venv/bin/python scripts/post_mortem/skill.py ROOT [--until 2026-12-16]

Exit 0 with the JSON, 2 when an input is missing or the series are too short.
"""

from __future__ import annotations

import math
import statistics as st
import sys
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import record as rec  # noqa: E402

T95 = 1.96
FLIPS = 20_000
SEED = 20261216


def _initial_capital(root: Path, book: str, until: str) -> float:
    """Starting capital in the book's own currency, back-solved from its ledger:
    cash today plus every buy and fee, minus every sale."""
    doc = rec.load_json(root / f"data/portfolios/{book}/portfolio.json")
    trades = rec.load_json(root / f"data/portfolios/{book}/trades.json")
    cash = float(doc["cash"])
    for t in trades:
        fee = float(t.get("fees") or 0.0)
        total = float(t["total"])
        if t["action"] == "BUY":
            cash += total + fee
        elif t["action"] == "SELL":
            cash -= total - fee
        else:
            raise rec.CannotRun(f"{book}: unknown trade action {t['action']!r}")
    return cash


def _interval(active: list[float]) -> dict:
    n = len(active)
    sd = st.stdev(active)
    total = sum(active) * 100
    half = T95 * sd * math.sqrt(n) * 100
    return {
        "blocks": n,
        "lead_pp": round(total, 2),
        "low_pp": round(total - half, 2),
        "high_pp": round(total + half, 2),
        "t": round(st.mean(active) / (sd / math.sqrt(n)), 2),
        "visible_pp": round(rec.Z_80 * sd * math.sqrt(n) * 100, 1),
    }


def _market_adjusted(own: list[float], bench: list[float]) -> tuple[dict, list[float]]:
    n, mb = len(own), st.mean(bench)
    spread = sum((b - mb) ** 2 for b in bench)
    slope = sum((b - mb) * a for a, b in zip(own, bench)) / spread if spread > 1e-12 else 0.0
    left = [a - slope * b for a, b in zip(own, bench)]
    alpha = st.mean(left)
    s2 = sum((x - alpha) ** 2 for x in left) / (n - 2)
    se = math.sqrt(s2 * (1 / n + (mb ** 2 / spread if spread > 1e-12 else 0.0)))
    return {
        "slope": round(slope, 2),
        "lead_pp": round(alpha * n * 100, 2),
        "t": round(alpha / se, 2),
        "visible_pp": round(rec.Z_80 * se * n * 100, 1),
    }, left


def _split(active: list[float], ends: list[str], cut: str) -> dict:
    before = [a for a, d in zip(active, ends) if d < cut]
    after = [a for a, d in zip(active, ends) if d >= cut]
    if min(len(before), len(after)) < 3:
        raise rec.CannotRun(f"fewer than three blocks on one side of {cut}")
    se = math.sqrt(st.variance(before) / len(before) + st.variance(after) / len(after))
    per_block = st.mean(after) - st.mean(before)
    return {
        "before": _interval(before),
        "after": _interval(after),
        "change_per_block_pp": round(per_block * 100, 3),
        "t_of_change": round(per_block / se, 2),
        "visible_change_per_block_pp": round(rec.Z_80 * se * 100, 3),
    }


def _book(root: Path, book: str, until: str) -> tuple[dict, list[float], list[float], list[float], list[str]]:
    snaps = rec.snapshots(root, book, until)
    values = {s["date"]: float(s["portfolio_value"]) for s in snaps}
    exposure = {s["date"]: float(s["positions_value"]) / float(s["portfolio_value"]) for s in snaps}
    published = rec.series(root, book, "benchmark", until)
    converted, quoted = rec.benchmark_in_book_currency(root, book, until)
    coin = rec.series(root, book, "coinflip", until)
    dates = [d for d in sorted(values) if d in published and d in coin]
    if len(dates) <= 6 * rec.BLOCK:
        raise rec.CannotRun(f"{book}: {len(dates)} common dated rows up to {until}, too few")
    first, last = dates[0], dates[-1]
    capital = _initial_capital(root, book, until)
    own = values[last] / capital - 1
    bench_pub = published[last] / published[min(published)] - 1
    bench_conv = converted[last] / converted[min(converted)] - 1
    coin_ret = coin[last] / coin[min(coin)] - 1

    pick = lambda s: [s[d] for d in dates]  # noqa: E731
    wv, wb, wc = (rec.block_returns(pick(s), rec.BLOCK) for s in (values, converted, coin))
    ends = [dates[i] for i in range(rec.BLOCK, len(dates), rec.BLOCK)]
    vs_bench = [x - y for x, y in zip(wv, wb)]
    vs_coin = [x - y for x, y in zip(wv, wc)]
    adjusted, left = _market_adjusted(wv, wb)
    cash_effect = sum(
        (exposure[a] - 1) * (converted[b] / converted[a] - 1) for a, b in zip(dates, dates[1:])
    ) * 100
    row = {
        "book": book,
        "first": first,
        "last": last,
        "points": len(dates),
        "return_pct": round(own * 100, 2),
        "benchmark_quoted_in": quoted,
        "benchmark_published_pct": round(bench_pub * 100, 2),
        "benchmark_book_currency_pct": round(bench_conv * 100, 2),
        "coinflip_pct": round(coin_ret * 100, 2),
        "lead_published_pp": round((own - bench_pub) * 100, 2),
        "lead_pp": round((own - bench_conv) * 100, 2),
        "lead_coinflip_pp": round((own - coin_ret) * 100, 2),
        "mean_exposure_pct": round(st.mean(exposure[d] for d in dates) * 100, 1),
        "cash_effect_pp": round(cash_effect, 2),
        "vs_benchmark": _interval(vs_bench),
        "vs_coinflip": _interval(vs_coin),
        "market_adjusted": adjusted,
        "splits": {cut: _split(vs_bench, ends, cut) for cut in rec.SPLITS},
    }
    return row, vs_bench, vs_coin, left, ends


def _familywise(matrix: np.ndarray, flips: int, seed: int) -> dict:
    """Largest absolute book t against flips of whole blocks (books x blocks matrix).

    ``familywise_p`` and ``single_book_p`` count extremes of either sign. The
    ``_as_good_`` pair counts only leads, the question a reader asks of a winner."""
    n = matrix.shape[1]

    def tmax(m: np.ndarray) -> np.ndarray:
        return m.mean(axis=-1) / (m.std(axis=-1, ddof=1) / math.sqrt(n))

    observed = tmax(matrix)
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(flips, n))
    signed = np.array([tmax(matrix * s) for s in signs])
    null = np.abs(signed)
    top = int(np.abs(observed).argmax())
    bar = abs(observed[top]) - 1e-12
    return {
        "largest_t": round(float(observed[top]), 2),
        "book": rec.BOOKS[top],
        "familywise_p": round(float((null.max(axis=1) >= bar).mean()), 3),
        "single_book_p": round(float((null[:, top] >= bar).mean()), 3),
        "familywise_as_good_p": round(float((signed.max(axis=1) >= bar).mean()), 3),
        "single_book_as_good_p": round(float((signed[:, top] >= bar).mean()), 3),
        "flips": flips,
    }


def compute(root: Path, until: str, flips: int = FLIPS) -> dict:
    rows, active, versus_coin, adjusted, ends = [], [], [], [], []
    for b in rec.BOOKS:
        row, a, c, left, e = _book(root, b, until)
        rows.append(row)
        active.append(a)
        versus_coin.append(c)
        adjusted.append(left)
        ends.append(e)
    n = min(len(a) for a in active)
    if any(e[:n] != ends[0][:n] for e in ends):
        raise rec.CannotRun("the books' blocks do not end on the same dates")
    matrix = np.array([a[:n] for a in active])
    desk = [float(x) for x in matrix.mean(axis=0)]
    leads = [r["lead_pp"] for r in rows]
    published = [r["lead_published_pp"] for r in rows]
    coin_spread = [r["coinflip_pct"] - r["benchmark_book_currency_pct"] for r in rows]
    eurusd = rec.closes(root, "EURUSD=X", until)
    first, last = rows[0]["first"], rows[0]["last"]
    return {
        "until": until,
        "first": first,
        "last": last,
        "weeks": round(rec.years_between(first, last) * 365.25 / 7, 1),
        "eurusd_first": round(rec.last_on_or_before(eurusd, first), 4),
        "eurusd_last": round(rec.last_on_or_before(eurusd, last), 4),
        "dollar_vs_euro_pct": round(
            (rec.last_on_or_before(eurusd, first) / rec.last_on_or_before(eurusd, last) - 1) * 100, 2),
        "books": rows,
        "ahead_of_benchmark": sum(x > 0 for x in leads),
        "ahead_of_benchmark_published": sum(x > 0 for x in published),
        "ahead_of_coinflip": sum(r["lead_coinflip_pp"] > 0 for r in rows),
        "ahead_of_both": sum(r["lead_pp"] > 0 and r["lead_coinflip_pp"] > 0 for r in rows),
        "books_whose_interval_excludes_zero": [
            r["book"] for r in rows if r["vs_benchmark"]["low_pp"] > 0 or r["vs_benchmark"]["high_pp"] < 0],
        "books_whose_coinflip_interval_excludes_zero": [
            r["book"] for r in rows if r["vs_coinflip"]["low_pp"] > 0 or r["vs_coinflip"]["high_pp"] < 0],
        "smallest_visible_pp": min(r["vs_benchmark"]["visible_pp"] for r in rows if r["book"] != "monsieur-forex"),
        "largest_visible_pp": max(r["vs_benchmark"]["visible_pp"] for r in rows),
        "coinflip_minus_benchmark_pp": {
            "min": round(min(coin_spread), 2), "max": round(max(coin_spread), 2), "sd": round(st.stdev(coin_spread), 2)},
        "mean_lead_pp": round(st.mean(leads), 2),
        "desk": {
            "vs_benchmark": _interval(desk),
            "splits": {cut: _split(desk, ends[0][:n], cut) for cut in rec.SPLITS},
        },
        "market_adjusted": {
            "smallest_visible_pp": min(r["market_adjusted"]["visible_pp"] for r in rows if r["book"] != "monsieur-forex"),
            "largest_visible_pp": max(r["market_adjusted"]["visible_pp"] for r in rows),
            "best_book": _familywise(np.array([x[:n] for x in adjusted]), flips, SEED),
        },
        "best_book": _familywise(matrix, flips, SEED),
        "best_book_vs_coinflip": _familywise(np.array([c[:n] for c in versus_coin]), flips, SEED),
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

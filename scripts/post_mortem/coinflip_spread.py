"""Question 1, second half: how much a coin flip varies from one toss to another.

The record holds one coin flip per book: one random path. This script draws many
more with the same rules (``engine.baselines._step``: every calendar day the
whole book is redrawn as equal parts of up to ``max_positions`` names, whole
shares, no fees), over the universe each published row actually ran with, read
from git by ``scripts/restate_coinflip.schedule``. Nothing here uses today's
index membership, so a name that later grew into an index cannot help the
control.

For each book it prints the 5th, 50th and 95th percentile of the simulated
returns and the share of tosses the book beat.

**Control.** Toss 0 uses the book's own seed and is run twice: by this script
and by the engine's own daily step (``scripts/restate_coinflip.replay``).
``engine_gap_pp`` is the difference; above ``MAX_GAP_PP`` for any book the script
exits 2, because the simulation would then not follow the control's rules. Toss
0 does not land on the *published* coin flip and is not expected to: since
2026-10-06 each published day was drawn from the store as it stood that
evening, and one name more or less in a universe of a thousand changes every
later pick. ``published_toss_rank_pct`` says where the published path falls
among the simulated ones.

    .venv/bin/python scripts/post_mortem/coinflip_spread.py ROOT [--until 2026-12-16] [--tosses 1000]

ROOT must be the repository this script lives in, with its full git history (a
shallow clone exits 2). Takes a few minutes. Exit 0 with the JSON, 2 when it
cannot run.
"""

from __future__ import annotations

import math
import random
import sys
import tempfile
from datetime import date
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from engine import fx as _fx  # noqa: E402
from engine.baselines import _Closes, _draw  # noqa: E402
from engine.selectors.seeding import make_seed  # noqa: E402
from scripts import restate_coinflip as replay  # noqa: E402
from scripts.post_mortem import record as rec  # noqa: E402

TOSSES = 1000
MAX_GAP_PP = 0.05


def day_table(closes: _Closes, inputs, dates: list[str]) -> list[tuple[list[str], dict[str, float], int]]:
    """Per date: the sorted candidates, each one's price in the book's currency, and the breadth."""
    out = []
    for d, inp in zip(dates, inputs):
        if inp.registry_problem:
            raise rec.CannotRun(f"{d}: the instrument registry of that day failed closed")
        quotes = _draw(closes, inp.tickers, inp.excluded, (), d).quotes
        out.append((sorted(quotes), {t: q[1] * q[3] for t, q in quotes.items()}, inp.max_positions))
    return out


def toss(seed_name: str, dates: list[str], table, price, initial: float, path: list[float] | None = None) -> float:
    """The final value of one path; ``path``, when given, collects each day's value.
    ``price(ticker, date)`` prices a holding the day after it was drawn."""
    cash, held = initial, {}
    total = initial
    for d, (names, quoted, breadth) in zip(dates, table):
        total = cash + sum(n * (quoted.get(t) or price(t, d)) for t, n in held.items())
        if path is not None:
            path.append(total)
        k = min(max(breadth, 0), len(names))
        held, spent = {}, 0.0
        for t in random.Random(make_seed(seed_name, d)).sample(names, k):
            shares = math.floor(total / max(breadth, 1) / quoted[t])
            if shares > 0:
                held[t] = shares
                spent += shares * quoted[t]
        cash = total - spent
    return total


def prepare(root: Path, book: str, until: str, resolver):
    """What every toss of one book shares: the published rows, dates, inputs, closes, day table and pricer."""
    published = [r for r in rec.load_json(root / f"data/baselines/{book}/coinflip.json") if r["date"] <= until]
    if not published:
        raise rec.CannotRun(f"{book}: no coin flip up to {until}")
    dates = [r["date"] for r in published]
    relpath = f"data/baselines/{book}/coinflip.json"
    try:
        inputs = replay.schedule(root, "HEAD", book, relpath, dates, replay.PERIODS, resolver)
    except replay.Unknown as exc:
        raise rec.CannotRun(str(exc)) from exc
    closes = _Closes(sorted({t for i in inputs for t in i.tickers}), published[0]["currency"])
    table = day_table(closes, inputs, dates)

    def price(ticker: str, d: str) -> float:
        mark, (rate, why) = closes.at(ticker, d), closes.rate(closes.currency(ticker), d)
        if mark is None or rate is None:
            raise rec.CannotRun(f"{book} {d}: {ticker} cannot be valued ({why})")
        return mark[1] * rate

    return published, dates, inputs, closes, table, price


@_fx.store_cache()
def book_spread(root: Path, book: str, until: str, tosses: int, resolver) -> dict:
    published, dates, inputs, closes, table, price = prepare(root, book, until, resolver)
    initial = float(published[0]["portfolio_value"])
    own = toss(book, dates, table, price, initial) / initial - 1
    try:
        engine = replay.replay(book, None, initial, dates, inputs, closes=closes, frozen={})[-1]
    except replay.Unknown as exc:
        raise rec.CannotRun(str(exc)) from exc
    engine_ret = engine.portfolio_value / initial - 1
    pub = float(published[-1]["portfolio_value"]) / initial - 1
    rets = np.array([toss(f"{book}#{i}", dates, table, price, initial) for i in range(1, tosses + 1)]) / initial - 1
    snaps = rec.snapshots(root, book, until)
    from scripts.post_mortem.skill import _initial_capital

    mine = float(snaps[-1]["portfolio_value"]) / _initial_capital(root, book, until) - 1
    low, mid, high = np.percentile(rets, (5, 50, 95))
    return {
        "book": book,
        "return_pct": round(mine * 100, 2),
        "coinflip_published_pct": round(pub * 100, 2),
        "engine_gap_pp": round((own - engine_ret) * 100, 4),
        "p5_pct": round(float(low) * 100, 2),
        "median_pct": round(float(mid) * 100, 2),
        "p95_pct": round(float(high) * 100, 2),
        "width_pp": round(float(high - low) * 100, 1),
        "beaten_share_pct": round(float((rets < mine).mean()) * 100, 1),
        "published_toss_rank_pct": round(float((rets < pub).mean()) * 100, 1),
    }


def compute(root: Path, until: str, tosses: int) -> dict:
    date.fromisoformat(until)
    with tempfile.TemporaryDirectory(prefix="midas-toss-") as tmp:
        resolver = replay.TreeResolver(root, Path(tmp))
        rows = [book_spread(root, b, until, tosses, resolver) for b in rec.BOOKS]
    off = [r["book"] for r in rows if abs(r["engine_gap_pp"]) > MAX_GAP_PP]
    if off:
        raise rec.CannotRun(f"toss 0 does not follow the engine's own path for {', '.join(off)}")
    shares = [r["beaten_share_pct"] for r in rows]
    return {
        "until": until,
        "tosses": tosses,
        "books": rows,
        "narrowest_pp": min(r["width_pp"] for r in rows if r["book"] != "monsieur-forex"),
        "widest_pp": max(r["width_pp"] for r in rows),
        "books_above_p95": [r["book"] for r in rows if r["beaten_share_pct"] > 95],
        "books_below_p5": [r["book"] for r in rows if r["beaten_share_pct"] < 5],
        "books_above_median": sum(s > 50 for s in shares),
    }


def main(argv: list[str] | None = None) -> int:
    def extra(p):
        p.add_argument("--tosses", type=int, default=TOSSES, help=f"random paths per book (default {TOSSES})")

    return rec.run_cli(__doc__, lambda a: compute(a.root.resolve(), a.until, a.tosses), argv, extra)


if __name__ == "__main__":
    sys.exit(main())

"""Gate C outcome: every number the METHODOLOGY outcome entry quotes.

Read-only. Scores `the-manager` against `baseline-manager` over the window
pre-registered in METHODOLOGY `#gate-c-evaluation-2026-08-14`, from the
committed record, and prints one JSON object.

    .venv/bin/python scripts/gate_c_outcome.py [--start 2026-06-16] [--end 2026-12-16]

Exit 0 with the JSON; exit 2 when an input the answer needs is missing (a
snapshot on either window bound, a book's trades), never a partial answer.

Fee and tax notes. Fees are summed from each book's `trades.json` inside the
window. Modelled tax is `engine.tax_shadow.compute_tax_shadow` (French PFU) on
the window's trades: it taxes realised gains only, so the net-of-tax return
deducts the PFU due on disposals inside the window and nothing on open
positions. The entry states that limit.

Currency-label check (pre-registration item 3). Until commit `9dd54baaf`
(W7.3, 2026-08-07) the Manager's decision prompt rendered a position quoted in
a foreign currency as a bare native number under a labelled EUR cash line. The
script finds the first session whose parent commit contains that fix and lists
the foreign-quoted positions the Manager held on any window date before it.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from engine.tax_shadow import compute_tax_shadow  # noqa: E402

MANAGER = "the-manager"
BASELINE = "baseline-manager"
CURRENCY_FIX_SHA = "9dd54baaf"
DUST = 1e-9


class MissingInput(Exception):
    """An input the answer needs is absent; the caller exits 2."""


def _value_on(snaps: list[dict], day: str) -> float:
    for s in snaps:
        if s["date"] == day:
            return float(s["portfolio_value"])
    raise MissingInput(f"no snapshot dated {day}")


def _in_window(trades: list[dict], start: str, end: str) -> list[dict]:
    return [t for t in trades if start <= t["timestamp"][:10] <= end]


def _mean_exposure(snaps: list[dict], start: str, end: str) -> tuple[float, int]:
    pts = [s for s in snaps if start <= s["date"] <= end]
    if not pts:
        raise MissingInput(f"no snapshot inside {start}..{end}")
    ratios = [float(s["positions_value"]) / float(s["portfolio_value"]) for s in pts]
    return sum(ratios) / len(ratios), len(pts)


def _book(snaps: list[dict], trades: list[dict], start: str, end: str) -> dict:
    v0, v1 = _value_on(snaps, start), _value_on(snaps, end)
    window = _in_window(trades, start, end)
    fees = sum(float(t.get("fees", 0.0)) for t in window)
    shadow = compute_tax_shadow(window) if window else None
    pfu = 0.0
    if shadow:
        pfu = float(shadow["securities"]["lifetime_pfu"]) + float(shadow["crypto"]["lifetime_pfu"])
    exposure, points = _mean_exposure(snaps, start, end)
    return {
        "value_start": round(v0, 2),
        "value_end": round(v1, 2),
        # Snapshot values are already net of fees: fees left cash at fill time.
        "return_pct_net_of_fees": round((v1 / v0 - 1) * 100, 2),
        "fees": round(fees, 2),
        "pfu_on_realised": round(pfu, 2),
        "return_pct_net_of_fees_and_tax": round(((v1 - pfu) / v0 - 1) * 100, 2),
        "fills_in_window": len(window),
        "fills_lifetime": len(trades),
        "mean_exposure_pct": round(exposure * 100, 1),
        "valuation_points": points,
    }


def exposure_leg(m_snaps: list[dict], b_snaps: list[dict], levels: dict[str, float],
                 start: str, end: str) -> dict:
    """Bound on the gap explained by exposure alone (method of #gate-c-exposure-2026-09-18).

    Sums, over consecutive valuation points, the exposure difference at the
    earlier point times the market's return over the interval. `levels` is the
    MSCI World passive series, `data/baselines/global/msci_world.json`, the one
    the 2026-09-18 entry used. It is labelled EUR but is a dollar fund's own
    return, never converted (METHODOLOGY `#benchmark-currency-2026-12-24`);
    `scripts/benchmark_currency.py` gives this sum with the market in euros.
    """
    b_by = {s["date"]: s for s in b_snaps}
    pts = [s for s in m_snaps if start <= s["date"] <= end and s["date"] in b_by]
    missing = [s["date"] for s in pts if s["date"] not in levels]
    if missing:
        raise MissingInput(f"no market level on {missing[0]}")
    def exp(s: dict) -> float:
        return float(s["positions_value"]) / float(s["portfolio_value"])
    leg = 0.0
    for a, c in zip(pts, pts[1:]):
        r = levels[c["date"]] / levels[a["date"]] - 1
        leg += (exp(a) - exp(b_by[a["date"]])) * r
    return {
        "market": "msci_world (in dollars, data/baselines/global/msci_world.json)",
        "market_return_pct": round((levels[pts[-1]["date"]] / levels[pts[0]["date"]] - 1) * 100, 2),
        "intervals": len(pts) - 1,
        "exposure_leg_pp": round(leg * 100, 2),
    }


def dropped_zero_exits(reviews: dict[str, dict], start: str, end: str) -> list[dict]:
    """SELL decisions sized `size_eur == 0` — the defect of #manager-exit-drop-2026-07-27."""
    out = []
    for day in sorted(reviews):
        if not start <= day <= end:
            continue
        for pos in reviews[day].get("positions") or []:
            if pos.get("action") == "SELL" and pos.get("size_eur") == 0:
                out.append({"date": day, "ticker": pos.get("ticker")})
    return out


def foreign_holdings_before(
    trades: list[dict],
    start: str,
    fix_date: str,
    prompt_dates: list[str],
    currency_of: Callable[[str], str | None],
    book_currency: str = "EUR",
) -> list[dict]:
    """Foreign-quoted positions in the prompts of sessions strictly before `fix_date`.

    `prompt_dates` are session dates, one per rendered Manager decision
    (`data/orders/manager-review/<date>.json`), on the same calendar as fill
    timestamps and `fix_date`. Snapshot dates are not: before 2026-09-28 a
    snapshot was keyed on the market date, a trading day behind its session. A
    position filled at a session is in the prompt from the next session on.
    """
    out = []
    ordered = sorted(trades, key=lambda t: t["timestamp"])
    for day in sorted(d for d in prompt_dates if start <= d < fix_date):
        shares: dict[str, float] = {}
        for t in ordered:
            if t["timestamp"][:10] >= day:
                break
            sign = 1.0 if t["action"] == "BUY" else -1.0
            shares[t["ticker"]] = shares.get(t["ticker"], 0.0) + sign * float(t["shares"])
        held = sorted(
            tk for tk, n in shares.items() if n > DUST and (currency_of(tk) or "?") != book_currency
        )
        if held:
            out.append({"date": day, "tickers": held, "currencies": [currency_of(tk) for tk in held]})
    return out


def score(
    manager_snaps: list[dict],
    baseline_snaps: list[dict],
    manager_trades: list[dict],
    baseline_trades: list[dict],
    reviews: dict[str, dict],
    currency_of: Callable[[str], str | None],
    fix_date: str | None,
    market_levels: dict[str, float],
    start: str,
    end: str,
    threshold_fills: int = 100,
) -> dict:
    m = _book(manager_snaps, manager_trades, start, end)
    b = _book(baseline_snaps, baseline_trades, start, end)
    if fix_date is None:
        raise MissingInput(f"no session ran with {CURRENCY_FIX_SHA}")
    foreign = foreign_holdings_before(manager_trades, start, fix_date, list(reviews), currency_of)
    drops = dropped_zero_exits(reviews, start, end)
    return {
        "window": {"start": start, "end": end},
        MANAGER: m,
        BASELINE: b,
        "gap_pp_net_of_fees": round(m["return_pct_net_of_fees"] - b["return_pct_net_of_fees"], 2),
        "gap_pp_net_of_fees_and_tax": round(
            m["return_pct_net_of_fees_and_tax"] - b["return_pct_net_of_fees_and_tax"], 2
        ),
        "exposure": exposure_leg(manager_snaps, baseline_snaps, market_levels, start, end),
        "noise_statement": {
            "threshold_fills": threshold_fills,
            "manager_fills_lifetime": m["fills_lifetime"],
            "met": m["fills_lifetime"] >= threshold_fills,
        },
        "dropped_zero_exits": {"count": len(drops), "first": drops[0] if drops else None,
                               "last": drops[-1] if drops else None},
        "currency_labels": {
            "fix_sha": CURRENCY_FIX_SHA,
            "first_session_with_fix": fix_date,
            "unlabelled_foreign_holding_sessions": len(foreign),
            "first": foreign[0] if foreign else None,
            "last": foreign[-1] if foreign else None,
            "tickers": sorted({tk for f in foreign for tk in f["tickers"]}),
            "throughout_window": not foreign,
        },
    }


def first_session_with(sha: str) -> str | None:
    """Date of the first weekday-session commit whose parent contains `sha`."""
    log = subprocess.run(
        ["git", "-C", str(REPO), "log", "--reverse", "--format=%H %s",
         "--grep=^chore: weekday session ", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    for line in log:
        commit, subject = line.split(" ", 1)
        anc = subprocess.run(
            ["git", "-C", str(REPO), "merge-base", "--is-ancestor", sha, f"{commit}^"],
            capture_output=True,
        )
        if anc.returncode == 0:
            return subject.rsplit(" ", 1)[-1]
    return None


def _load(path: Path):
    if not path.exists():
        raise MissingInput(f"missing {path.relative_to(REPO)}")
    return json.loads(path.read_text())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--start", default="2026-06-16")
    ap.add_argument("--end", default="2026-12-16")
    args = ap.parse_args(argv)
    from engine.quotes import ticker_currency

    data = REPO / "data"
    try:
        reviews = {p.stem: json.loads(p.read_text())
                   for p in sorted((data / "orders" / "manager-review").glob("2026-*.json"))}
        out = score(
            _load(data / "portfolios" / MANAGER / "snapshots.json"),
            _load(data / "portfolios" / BASELINE / "snapshots.json"),
            _load(data / "portfolios" / MANAGER / "trades.json"),
            _load(data / "portfolios" / BASELINE / "trades.json"),
            reviews,
            ticker_currency,
            first_session_with(CURRENCY_FIX_SHA),
            {s["date"]: float(s["portfolio_value"])
             for s in _load(data / "baselines" / "global" / "msci_world.json")},
            args.start,
            args.end,
        )
    except MissingInput as exc:
        print(f"gate_c_outcome: unknown — {exc}", file=sys.stderr)
        return 2
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short=9", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    out["scored_at_sha"] = head
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

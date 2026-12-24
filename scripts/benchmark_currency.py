"""Published leads against the same leads with the benchmark in the book's currency.

Read-only. Prints the leads, benchmark returns, MSCI World returns and Gate C
sums of the METHODOLOGY entry `#benchmark-currency-2026-12-24`. The euro books'
passive benchmarks, and the MSCI World reference, are the price ratio of a fund
quoted in dollars, published under a euro label and never converted. This
script converts them and changes no published row.

    .venv/bin/python scripts/benchmark_currency.py [--on 2026-12-16]

One rate everywhere: the newest stored `EURUSD=X` close on or before the date
of the row. `corrected` starts from the published board, so it differs from
the published lead by the conversion and by nothing else. Two checks run
first, and either can fail: the published benchmark must match the fund's own
closes, unconverted, and the stored rate must match the one the board implies
for the dollar books.

Exit 0 with one JSON object; exit 2 when an input is missing or a check fails
(unknown, never a partial answer).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.gate_c_outcome import MissingInput, exposure_leg  # noqa: E402

DAY_ONE = "2026-04-17"
GATE_C = ("2026-06-16", "2026-12-16")
#: A session values its FX at the previous completed bar, so the board's rate
#: can sit one day away from the stored one: about 1%, never 9%.
RATE_TOLERANCE = 0.015
#: A crypto benchmark marks at the previous completed bar; a fund's does not.
FUND_TOLERANCE_PP = 0.05


def on_or_before(series: dict[str, float], day: str) -> tuple[str, float]:
    dates = [d for d in series if d <= day]
    if not dates:
        raise MissingInput(f"no value on or before {day}")
    last = max(dates)
    return last, series[last]


def dollar_gain(eurusd: dict[str, float], start: str, end: str) -> float:
    """What one dollar gained in euros: 1.095 when it went up 9.5%."""
    return on_or_before(eurusd, start)[1] / on_or_before(eurusd, end)[1]


def check_rate(eurusd: dict[str, float], rows: list[dict], day: str) -> float:
    """The dollar's gain the board itself implies, or MissingInput if ours is far off."""
    implied = [(1 + r["return_pct"] / 100) / (1 + r["return_local_pct"] / 100)
               for r in rows if r["currency"] == "USD"]
    if not implied:
        raise MissingInput("no dollar book on the board to check the rate against")
    ours = dollar_gain(eurusd, DAY_ONE, day)
    if any(abs(ours / i - 1) > RATE_TOLERANCE for i in implied):
        raise MissingInput(f"stored rate gives {ours:.4f}, the board implies {implied[0]:.4f}")
    return implied[0]


def leads(rows: list[dict], funds: dict[str, tuple[str | None, str]], eurusd: dict[str, float],
          day: str) -> list[dict]:
    """One line per book, in the corrected order. `funds`: agent -> (ticker, quote currency)."""
    gain = dollar_gain(eurusd, DAY_ONE, day)
    out = []
    for r in rows:
        ticker, quote = funds[r["agent"]]
        published = r["vs_benchmark_pp"]
        bench = r["return_local_pct"] - published
        affected = quote != r["currency"]
        if affected and (quote, r["currency"]) != ("USD", "EUR"):
            raise MissingInput(f"{r['agent']}: no rule for a {quote} fund in a {r['currency']} book")
        converted = ((1 + bench / 100) * gain - 1) * 100 if affected else bench
        out.append({
            "agent": r["agent"], "book_currency": r["currency"], "benchmark": ticker,
            "benchmark_quoted_in": quote, "affected": affected,
            "book_return_pct": round(r["return_local_pct"], 2),
            "benchmark_published_pct": round(bench, 2),
            "benchmark_in_book_currency_pct": round(converted, 2),
            "lead_published_pp": round(published, 2),
            "lead_corrected_pp": round(r["return_local_pct"] - converted, 2),
            "rank_published": r["rank"],
        })
    out.sort(key=lambda x: -x["lead_corrected_pp"])
    for i, x in enumerate(out, start=1):
        x["rank_corrected"] = i
    return out


def in_euros(levels: dict[str, float], eurusd: dict[str, float]) -> dict[str, float]:
    return {d: v / on_or_before(eurusd, d)[1] for d, v in levels.items()}


def _load(path: Path):
    if not path.exists():
        raise MissingInput(f"missing {path.relative_to(REPO)}")
    return json.loads(path.read_text())


def _closes(ticker: str) -> dict[str, float]:
    path = REPO / "data" / "market" / "ohlcv" / f"{ticker}.jsonl"
    if not path.exists():
        raise MissingInput(f"missing {path.relative_to(REPO)}")
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {r["date"]: float(r["close"]) for r in rows}


def report(day: str) -> dict:
    from engine.config import get_config
    from engine.quotes import ticker_currency

    data = REPO / "data"
    rows = _load(data / "output" / f"{day}.json")["leaderboard"]
    if any(r.get("vs_benchmark_pp") is None for r in rows):
        raise MissingInput(f"the {day} board carries no benchmark-relative figure")
    roster = get_config().roster
    funds: dict[str, tuple[str | None, str]] = {}
    for r in rows:
        spec = roster[r["agent"]].benchmark
        if spec.is_cash_flat:
            funds[r["agent"]] = (None, spec.currency)
            continue
        quote = ticker_currency(spec.ticker)
        if quote is None:
            raise MissingInput(f"{spec.ticker}: quote currency unresolved")
        funds[r["agent"]] = (spec.ticker, quote)

    eurusd = _closes("EURUSD=X")
    implied = check_rate(eurusd, rows, day)
    books = leads(rows, funds, eurusd, day)
    for b in books:
        if b["affected"]:
            closes = _closes(b["benchmark"])
            native = (on_or_before(closes, day)[1] / closes[DAY_ONE] - 1) * 100
            if abs(native - b["benchmark_published_pct"]) > FUND_TOLERANCE_PP:
                raise MissingInput(f"{b['agent']}: published benchmark is not {b['benchmark']}'s own ratio")

    world = {s["date"]: float(s["portfolio_value"])
             for s in _load(data / "baselines" / "global" / "msci_world.json")}
    world_eur = in_euros(world, eurusd)
    manager = _load(data / "portfolios" / "the-manager" / "snapshots.json")
    control = _load(data / "portfolios" / "baseline-manager" / "snapshots.json")

    def window(levels: dict[str, float], start: str, end: str) -> dict:
        leg = exposure_leg(manager, control, levels, start, end)
        return {"market_return_pct": leg["market_return_pct"], "exposure_leg_pp": leg["exposure_leg_pp"]}

    def ret(levels: dict[str, float], end: str) -> float:
        return round((on_or_before(levels, end)[1] / levels[DAY_ONE] - 1) * 100, 2)

    rate_day, rate = on_or_before(eurusd, day)
    return {
        "on": day,
        "eurusd": {"day_one": round(eurusd[DAY_ONE], 4), "rate": round(rate, 4), "rate_date": rate_day,
                   "dollar_gain_pct": round((dollar_gain(eurusd, DAY_ONE, day) - 1) * 100, 2),
                   "dollar_gain_implied_by_board_pct": round((implied - 1) * 100, 2)},
        "ahead_published": sum(b["lead_published_pp"] > 0 for b in books),
        "ahead_corrected": sum(b["lead_corrected_pp"] > 0 for b in books),
        "books": books,
        "msci_world_since_day_one": {"published_pct": ret(world, day), "in_euros_pct": ret(world_eur, day)},
        "manager_windows": {
            f"{s}..{e}": {"published": window(world, s, e), "in_euros": window(world_eur, s, e)}
            for s, e in (GATE_C, (GATE_C[0], "2026-09-16"))
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--on", default="2026-12-16", help="date of a published session bundle")
    args = ap.parse_args(argv)
    try:
        out = report(args.on)
    except MissingInput as exc:
        print(f"benchmark_currency: unknown — {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

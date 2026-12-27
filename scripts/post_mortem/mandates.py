"""Question 3: did the mandates leave room for a view, at a scale one could measure?

Prints one JSON object. For each of the ten books, up to the cut-off:

- activity: the desk's weekday sessions, the share of them where the book wrote
  an order and the share where it wrote a buy, the orders written, cancelled by
  the book itself, and filled (on the broker's clock);
- room: average share of the book invested, fees paid as a share of the starting
  capital;
- scale: the yearly tracking error against the benchmark in the book's own
  currency, on blocks of five valuation points, and ``years_to_see_5pp``, the
  years needed to see a true lead of ``LEAD_PP`` points a year 80% of the time at
  95% one-sided confidence. ``ir_needed_for_5pp`` is the lead divided by the
  tracking error: how good the book would have had to be to earn it at all.

A book is ``too_quiet`` when earning ``LEAD_PP`` a year would take more skill per
unit of risk than ``MAX_IR``, a level almost no manager keeps for a decade: its
mandate could not express a view that mattered, however right it was. A book
that is not too quiet is measurable only in ``years_to_see_5pp`` years.

``ir_visible`` is the same for every book: the skill per unit of risk this one
window could have shown.

For the currency book the script also counts the orders on pairs quoted with the
euro first. The broker holds a position as euros times units, so a buy of such a
pair by a euro book changes nothing except fees until the pair was handled.

    .venv/bin/python scripts/post_mortem/mandates.py ROOT [--until 2026-12-16]

Exit 0 with the JSON, 2 when an input is missing.
"""

from __future__ import annotations

import math
import statistics as st
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import record as rec  # noqa: E402

LEAD_PP = 5.0
MAX_IR = 1.0


def sessions(root: Path, until: str) -> list[str]:
    days = sorted(p.stem for p in (root / "data/output").glob("20??-??-??.json") if p.stem <= until)
    days = [d for d in days if rec.is_weekday(d)]
    if not days:
        raise rec.CannotRun("no session bundle in data/output")
    return days


def compute(root: Path, until: str) -> dict:
    days = sessions(root, until)
    authored = rec.orders(root, until)
    fills = {f["order_id"]: f for f in rec.fills(root, until)}
    filled = fills.keys()
    cancelled = {r["target_order_id"] for p in sorted((root / "data/orders/cancels").glob("20*.jsonl"))
                 if p.stem <= until for r in rec.jsonl_rows(p)}
    rows, years = [], None
    for book in rec.BOOKS:
        mine = [o for o in authored.values() if o["agent_id"] == book]
        if not mine:
            raise rec.CannotRun(f"{book} wrote no order")
        snaps = rec.snapshots(root, book, until)
        values = {s["date"]: float(s["portfolio_value"]) for s in snaps}
        bench, _ = rec.benchmark_in_book_currency(root, book, until)
        dates = [d for d in sorted(values) if d in bench]
        years = rec.years_between(dates[0], dates[-1])
        active = [x - y for x, y in zip(rec.block_returns([values[d] for d in dates], rec.BLOCK),
                                        rec.block_returns([bench[d] for d in dates], rec.BLOCK))]
        te = st.stdev(active) * math.sqrt(len(active) / years) * 100
        capital = values[dates[0]]
        wrote = {o["day"] for o in mine}
        bought = {o["day"] for o in mine if o["action"] == "BUY"}
        rows.append({
            "book": book,
            "orders": len(mine),
            "own_cancels": sum(o["order_id"] in cancelled for o in mine),
            "fills": sum(o["order_id"] in filled for o in mine),
            "sessions_with_order_pct": round(len(wrote & set(days)) / len(days) * 100),
            "sessions_with_buy_pct": round(len(bought & set(days)) / len(days) * 100),
            "invested_pct": round(st.mean(float(s["positions_value"]) / float(s["portfolio_value"]) for s in snaps) * 100),
            "fees_pct": round(sum(float(fills[o["order_id"]].get("fees") or 0) for o in mine if o["order_id"] in filled) / capital * 100, 2),
            "tracking_error_pp": round(te, 1),
            "ir_needed_for_5pp": round(LEAD_PP / te, 2),
            "years_to_see_5pp": round((rec.Z_80 * te / LEAD_PP) ** 2, 1),
            "too_quiet": LEAD_PP / te > MAX_IR,
        })
    forex = [o for o in authored.values() if o["agent_id"] == "monsieur-forex"]
    euro_first = [o for o in forex if o["ticker"].startswith("EUR")]
    loud = [r for r in rows if not r["too_quiet"]]
    return {
        "until": until,
        "sessions": len(days),
        "first_session": days[0],
        "years": round(years, 3),
        "ir_visible": round(rec.Z_80 / math.sqrt(years), 2),
        "books": rows,
        "orders": sum(r["orders"] for r in rows),
        "fills": sum(r["fills"] for r in rows),
        "own_cancels": sum(r["own_cancels"] for r in rows),
        "own_cancels_pct": round(sum(r["own_cancels"] for r in rows) / sum(r["orders"] for r in rows) * 100),
        "too_quiet": [r["book"] for r in rows if r["too_quiet"]],
        "years_to_see_5pp_min": min(r["years_to_see_5pp"] for r in loud) if loud else None,
        "years_to_see_5pp_max": max(r["years_to_see_5pp"] for r in loud) if loud else None,
        "forex": {"orders": len(forex), "euro_first_orders": len(euro_first),
                  "euro_first_fills": sum(o["order_id"] in filled for o in euro_first),
                  "last_euro_first_order": max((o["day"] for o in euro_first), default=None)},
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

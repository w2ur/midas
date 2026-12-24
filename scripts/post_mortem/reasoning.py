"""Question 5: do the numbers in the agents' reasons match the record?

Four mechanical checks over every order the ten traders authored up to the
cut-off, each on a figure the record can settle:

- **close**: a closing price quoted for the ordered instrument, against its
  stored closes of the last ``CLOSE_WINDOW`` trading days;
- **cost**: a purchase cost quoted with a currency sign, against the average
  cost and the individual fills replayed from the ledger;
- **size**: "N% of the book" on a buy, against the order's share of the book and
  the position's share before and after it;
- **fee**: the crypto fee rate an agent says it pays, against the rate the
  broker charged from 2026-06-13.

A figure that does not match is not yet an agent's error: the sentence may
quote another instrument, an intraday price or a target. Every unmatched figure
is therefore listed, and ``docs/post-mortem/claims.csv`` holds a hand verdict
for each: ``wrong``, ``inherited`` (wrong because the platform told the agent
so), ``right`` (a hypothetical or an older date the machine did not try),
``other`` (the figure measures something else, so it is left out), ``unclear``.
The error rate counts ``wrong`` and ``inherited``. The verdicts are the work of
the Claude session that wrote this script, not of an independent reader. A
listed figure without a verdict, or a verdict for a figure that is no longer
listed, exits 2.

**Control.** Each figure is also moved (1.3% for a price, half as much again for
a share of the book) and checked again. ``chance_pct`` is how often the moved
figure still matches; above ``MAX_CHANCE_PCT`` the check proves nothing and the
script exits 2.

A fifth count, **outside**, is of figures the desk never supplied (valuation
ratios and the like), before and after the 2026-09-25 persona fix.

    .venv/bin/python scripts/post_mortem/reasoning.py ROOT [--until 2026-12-16] [--unmatched FILE]

``--unmatched FILE`` writes the figures that need a verdict and stops there.
Exit 0 with the JSON, 2 when an input or a verdict is missing.
"""

from __future__ import annotations

import csv
import math
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import decisions, record as rec  # noqa: E402

CLOSE_WINDOW = 130
FEE_START = "2026-06-13"
PERSONA_FIX = "2026-09-25"
SHIFT = 0.013  # the control: the same figure moved by 1.3%, which should not match
SIZE_SHIFT = 1.5  # the control for a share of the book: the same figure times 1.5
MAX_CHANCE_PCT = 25.0  # above this the check cannot tell a right figure from a wrong one
VERDICTS = ("wrong", "inherited", "other", "right", "unclear")
CLAIMS = "docs/post-mortem/claims.csv"

NUM = r"(\d[\d,]*(?:\.\d+)?)"
CLOSE = re.compile(rf"\bclosed\s+(?:at\s+|back\s+at\s+)?[€$£]?{NUM}(?![\d%.]*\s?(?:%|x\b|M\b|k\b))|"
                   rf"[€$£]?{NUM}\s+close\b(?!\s+(?:above|below|back|under|over))", re.I)
COST = re.compile(rf"(?:cost basis|basis|cost|blend(?:ed)?|average|avg|entry|fill)\s*(?:of|at|is|was|~|@)?\s*[~@]?[€$£]\s?{NUM}|"
                  rf"[€$£]\s?{NUM}\s+(?:cost basis|basis|blend(?:ed)?|average|entry|fill)\b", re.I)
SIZE = re.compile(r"(\d+(?:\.\d+)?)\s?%\s+(?:of\s+)?(?:the\s+|my\s+|a\s+~?[\d,.€$k]+\s?(?:EUR|USD)?\s+)?(?:book|NAV|portfolio)\b", re.I)
CAP = re.compile(r"(?:cap|limit|max(?:imum)?|ceiling|under|below|over|above|inside|floor|minimum|between|to)\s*(?:of\s+|my\s+|the\s+|a\s+)*[~≤<>]?$", re.I)
FEE = re.compile(r"\b(26|52|40|80)\s?bps?\b|\b0\.(26|52|40|80)\s?%(?=\s+(?:\w+\s+)?(?:fee|taker|round))", re.I)
OUTSIDE = re.compile(
    r"(?:P/E|D/E|debt[/ -](?:to-)?equity|EV/EBITDA|PEG)\s*(?:of|at|~|under|sub-?|around|near)?\s*[~<]?\s?\d|"
    r"\d+(?:\.\d+)?x\s+(?:earnings|forward|EBITDA|sales)|\d+x forward|sub-\d+\s+P/E|"
    r"(?:FCF|EPS|revenue|dividend yield|earnings)\s*(?:yield|growth)?\s*(?:of|at|~)?\s*[+~]?\s?\d+(?:\.\d+)?\s?%|"
    r"\d+(?:\.\d+)?\s?%\s+(?:dividend yield|yield|FCF|EPS|revenue growth|dividend growth)", re.I)


def number(text: str) -> float:
    return float(text.replace(",", ""))


def step(text: str) -> float:
    """Half a unit in the last place the agent wrote, the room its rounding needs."""
    decimals = len(text.split(".")[1]) if "." in text else 0
    return 0.5 * 10 ** -decimals


def matches(stated: str, truths, slack: float = 0.0001, shift: float = 0.0) -> bool:
    x = number(stated) * (1 + shift)
    return any(abs(x - t) <= step(stated) * 1.02 + abs(t) * slack for t in truths)


def _first(m: re.Match) -> str:
    return next(g for g in m.groups() if g)


def _plausible(x: float, close: float | None) -> bool:
    return close is not None and 0.5 * close <= x <= 2 * close


def scan(root: Path, until: str) -> tuple[list[dict], list[dict]]:
    """Every checked figure as {check, order_id, stated, matched, excerpt}, and the orders."""
    rows = decisions.replay(root, until)
    prices = decisions.Prices(root, until)
    fills: dict[tuple[str, str], list[float]] = {}
    authored = rec.orders(root, until)
    for f in rec.fills(root, until):
        o = authored[f["order_id"]]
        if o["action"] == "BUY":
            fills.setdefault((o["agent_id"], o["ticker"]), []).append(float(f["fill_price"]))
    found = []

    def add(check: str, row: dict, m: re.Match, stated: str, ok: bool, by_chance: bool) -> None:
        text = " ".join(row["reasoning"].split())
        raw = row["reasoning"]
        found.append({
            "check": check, "order_id": row["order_id"], "stated": stated, "matched": ok, "by_chance": by_chance,
            "excerpt": " ".join(raw[max(0, m.start() - 110):m.end() + 70].split()) or text[:180],
        })

    for row in rows:
        text = row["reasoning"] or ""
        window = prices.before(row["ticker"], row["day"], CLOSE_WINDOW)
        for m in CLOSE.finditer(text):
            s = _first(m)
            if "." in s and _plausible(number(s), row["close"]):
                closes = [b["close"] for b in window]
                add("close", row, m, s, matches(s, closes), matches(s, closes, shift=SHIFT))
        for m in COST.finditer(text):
            s = _first(m)
            if row["avg_cost"] and _plausible(number(s), row["avg_cost"]):
                truths = [row["avg_cost"], *fills.get((row["agent_id"], row["ticker"]), [])]
                add("cost", row, m, s, matches(s, truths, 0.003), matches(s, truths, 0.003, SHIFT))
        if row["action"] == "BUY" and row["book_value"]:
            truths = size_shares(root, prices, row)
            for m in SIZE.finditer(text):
                if CAP.search(text[max(0, m.start() - 24):m.start()]):
                    continue
                s = m.group(1)
                near = lambda x: any(abs(x - v) <= 1.0 + step(s) for v in truths)  # noqa: B023,E731
                add("size", row, m, s, near(number(s)), near(number(s) * SIZE_SHIFT))
    return found, rows


def size_shares(root: Path, prices: decisions.Prices, row: dict) -> list[float]:
    """The order, the position before it and the position after it, as percentages of the
    book, at each of the two newest closes and at the trigger level."""
    try:
        quoted = rec.ticker_currency(root, row["ticker"])
    except rec.CannotRun:
        return []
    home = "USD" if row["agent_id"].endswith("-usd") else "EUR"
    rate = cross(prices, quoted, home, row["day"])
    if rate is None:
        return []
    levels = [row["close"], row["previous_close"], row["trigger"]["level"] if row["trigger"] else None]
    sizes = [n for n in (row["shares"], row["held"], row["held"] + row["shares"]) if n]
    return [n * p * rate / row["book_value"] * 100 for p in levels if p for n in sizes]


def cross(prices: decisions.Prices, quoted: str, home: str, day: str) -> float | None:
    """Units of ``home`` per unit of ``quoted`` at the newest stored rate."""
    def in_usd(ccy: str) -> float | None:
        if ccy == "USD":
            return 1.0
        for ticker, invert in ((f"{ccy}USD=X", False), (f"USD{ccy}=X", True)):
            bar = prices.before(ticker, day, 1)
            if bar:
                return 1 / bar[0]["close"] if invert else bar[0]["close"]
        return None
    a, b = in_usd(quoted), in_usd(home)
    return a / b if a and b else None


def key(f: dict) -> tuple[str, str, str]:
    return f["check"], f["order_id"], f["stated"]


def load_verdicts(path: Path) -> dict[tuple[str, str, str], dict]:
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError as exc:
        raise rec.CannotRun(f"cannot read {path}: {exc}") from exc
    out = {}
    for r in rows:
        if r.get("verdict") not in VERDICTS:
            raise rec.CannotRun(f"{path}: {r.get('order_id')} has verdict {r.get('verdict')!r}")
        out[(r["check"], r["order_id"], r["stated"])] = r
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def fee_claims(rows: list[dict]) -> dict:
    late = [r for r in rows if r["day"] >= FEE_START and r["ticker"].split("-")[-1] in ("EUR", "USD")]
    hits: dict[str, list[str]] = {"26": [], "40": []}
    for r in late:
        for m in FEE.finditer(r["reasoning"] or ""):
            bps = m.group(1) or m.group(2)
            hits["26" if bps in ("26", "52") else "40"].append(r["order_id"])
    wrong = sorted(set(hits["26"]))
    return {
        "crypto_orders_since_fees": len(late),
        "state_the_old_rate": len(wrong),
        "state_the_charged_rate": len(set(hits["40"])),
        "books_stating_the_old_rate": sorted({w.split("_")[2] for w in wrong}),
    }


def outside_figures(rows: list[dict]) -> dict:
    steady = [r for r in rows if r["agent_id"].startswith("steady-eddie") and r["action"] == "BUY"]
    before = [r for r in steady if r["day"] < PERSONA_FIX]
    after = [r for r in steady if r["day"] >= PERSONA_FIX]
    if not before or not after:
        raise rec.CannotRun("no steady-eddie buy on one side of the persona fix")
    hit = lambda rs: [r["order_id"] for r in rs if OUTSIDE.search(r["reasoning"] or "")]  # noqa: E731
    return {"buys_before": len(before), "with_figure_before": len(hit(before)),
            "buys_after": len(after), "with_figure_after": len(hit(after))}


def compute(root: Path, until: str) -> dict:
    found, rows = scan(root, until)
    verdicts = load_verdicts(root / CLAIMS)
    open_ = {key(f) for f in found if not f["matched"]}
    missing, stale = open_ - verdicts.keys(), verdicts.keys() - open_
    if missing:
        raise rec.CannotRun(f"{len(missing)} unmatched figures have no verdict in {CLAIMS}, e.g. {sorted(missing)[0]}")
    if stale:
        raise rec.CannotRun(f"{len(stale)} verdicts in {CLAIMS} match no unmatched figure, e.g. {sorted(stale)[0]}")
    checks = {}
    for name in ("close", "cost", "size"):
        mine = [f for f in found if f["check"] == name]
        if not mine:
            raise rec.CannotRun(f"the {name} check found no figure")
        by = {v: sum(1 for f in mine if not f["matched"] and verdicts[key(f)]["verdict"] == v) for v in VERDICTS}
        chance = sum(f["by_chance"] for f in mine) / len(mine) * 100
        if chance > MAX_CHANCE_PCT:
            raise rec.CannotRun(f"the {name} check matches {chance:.0f}% of deliberately wrong figures")
        judged = len(mine) - by["other"] - by["unclear"]
        bad = by["wrong"] + by["inherited"]
        low, high = wilson(bad, judged)
        checks[name] = {
            "figures": len(mine), "orders": len({f["order_id"] for f in mine}),
            "matched_by_machine": sum(f["matched"] for f in mine), "read_by_hand": sum(by.values()), **by,
            "chance_pct": round(chance, 1), "judged": judged, "wrong_pct": round(bad / judged * 100, 2),
            "wrong_low_pct": round(low * 100, 2), "wrong_high_pct": round(high * 100, 2),
        }
    judged = sum(c["judged"] for c in checks.values())
    wrong = sum(c["wrong"] + c["inherited"] for c in checks.values())
    low, high = wilson(wrong, judged)
    return {
        "until": until,
        "orders": len(rows),
        "orders_by_book": {b: sum(r["agent_id"] == b for r in rows) for b in rec.BOOKS},
        "checks": checks,
        "all": {"figures": sum(c["figures"] for c in checks.values()), "judged": judged, "wrong": wrong,
                "inherited": sum(c["inherited"] for c in checks.values()),
                "wrong_pct": round(wrong / judged * 100, 2),
                "wrong_low_pct": round(low * 100, 2), "wrong_high_pct": round(high * 100, 2),
                "read_by_hand": sum(c["read_by_hand"] for c in checks.values())},
        "wrong_figures": [
            {"check": f["check"], "order_id": f["order_id"], "stated": f["stated"],
             "verdict": verdicts[key(f)]["verdict"], "why": verdicts[key(f)]["why"]}
            for f in found if not f["matched"] and verdicts[key(f)]["verdict"] in ("wrong", "inherited")],
        "fee": fee_claims(rows),
        "outside": outside_figures(rows),
    }


def main(argv: list[str] | None = None) -> int:
    def extra(p):
        p.add_argument("--unmatched", type=Path, metavar="FILE")

    def go(args):
        if not args.unmatched:
            return compute(args.root, args.until)
        found, _ = scan(args.root, args.until)
        seen = {}
        for f in found:
            if not f["matched"]:
                seen.setdefault(key(f), f)
        with args.unmatched.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["check", "order_id", "stated", "excerpt"])
            w.writerows([*k, f["excerpt"]] for k, f in seen.items())
        return {"unmatched": len(seen), "found": len(found), "by_chance": {
            c: f"{sum(f['by_chance'] for f in found if f['check'] == c)}/{sum(f['check'] == c for f in found)}"
            for c in ("close", "cost", "size")}}

    return rec.run_cli(__doc__, go, argv, extra)


if __name__ == "__main__":
    sys.exit(main())

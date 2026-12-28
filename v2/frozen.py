#!/usr/bin/env python3
"""Which prices of Season 2 are frozen, and how a person lets one go.

    python v2/frozen.py
    python v2/frozen.py release NVDA --price 12.57 --why "checked on the exchange's site"

The engine freezes a name by itself when its price is missing or looks wrong
(`v2/duel/engine.py`, `far_off` and `sound`). Only a person releases it, once the
price has been checked somewhere else. The release, its price and its reason are
saved in the season's public record.

The price to give is the supplier's, for the day the program names. It must agree
with the supplier's file to 1%: when the two differ, the supplier is still wrong and
the name stays frozen. If the shares were split, write it in `v2/splits.json` first.

Exit 0: nothing is frozen, or the release is saved. 1: a name is frozen, or the
release is refused. 2: could not run, which is never the same thing as healthy.
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from v2.duel.calendar import SEASON_2  # noqa: E402
from v2.duel.cast import ACCOUNTS, CHARACTERS, COMPANIES, MACHINES, is_crypto  # noqa: E402
from v2.duel.engine import (  # noqa: E402
    DIVIDED,
    REAL_MOVE,
    Event,
    LedgerError,
    Season,
    far_off,
    missed_splits,
    release,
)
from v2.duel.ledger import append, parse, replay  # noqa: E402
from v2.duel.prices import SPLITS, STORE, Prices, Splits, known_splits  # noqa: E402

DATA = ROOT / "v2" / "data"
AGREES = 0.01


class Refused(Exception):
    """The release is not possible as asked."""


def current_ledger(data: Path) -> tuple[Path, list[Event], Season] | None:
    """The record settled last: a rehearsal stops counting once the season starts."""
    found = []
    for path in sorted(data.glob("*/ledger.jsonl")):
        events = parse(path.read_text("utf-8"))
        found.append((path, events, replay(events)))
    return max(
        found, default=None,
        key=lambda f: f[2].settled.day if f[2].settled else date.min,
    )


def latest(prices: Prices, season: Season, ticker: str) -> tuple[date, float] | None:
    """The supplier's last close among the days already settled, if it is newer than
    the name's last sound price."""
    day = season.settled.day
    if is_crypto(ticker) and season.settled.part == "stocks":
        day -= timedelta(days=1)
    since = season.close_day.get(ticker, day - timedelta(days=8))
    while day > since:
        close = (prices.bar(ticker, day) or {}).get("close")
        if isinstance(close, (int, float)) and math.isfinite(close) and close > 0:
            return day, float(close)
        day -= timedelta(days=1)
    return None


def report(ledger: Path, events: list[Event], season: Season, prices: Prices) -> str:
    """One paragraph per frozen name, for the alert. Empty when there is none."""
    over = season.settled and season.settled.day >= SEASON_2.end
    lines = []
    for ticker, since in {} if over else season.frozen.items():
        why = next(
            e["why"] for e in reversed(events) if e["kind"] == "freeze" and e["ticker"] == ticker
        )
        holders = [
            {**CHARACTERS, **MACHINES}[a] for a in ACCOUNTS if ticker in season.books[a].positions
        ]
        sound = (
            f"{season.closes[ticker]:.6g} on {season.close_day[ticker]}"
            if ticker in season.closes else "none this season"
        )
        new = latest(prices, season, ticker) if season.settled else None
        price = f"--price {new[1]:.6g} " if new else ""
        lines.append(
            f"- **{COMPANIES[ticker]} (`{ticker}`)**, frozen since {since}: {why}.\n"
            f"  Last sound price: {sound}. The supplier now says: "
            + (f"{new[1]:.6g} for {new[0]}" if new else "nothing newer") + ".\n"
            f"  Held by: {', '.join(holders) or 'nobody'}.\n"
            f"  Once checked elsewhere: `python v2/frozen.py release {ticker} {price}"
            f'--why "..."` ({ledger.parent.name})'
        )
    return "\n".join(lines)


def decide(
    season: Season, prices: Prices, splits: Splits, ticker: str, price: float | None,
    why: str, unit: str | None,
) -> tuple[Season, list[Event], str]:
    """The release as events, with a sentence saying what it changes."""
    if ticker not in season.frozen:
        raise Refused(f"{ticker} is not frozen")
    if not why.strip():
        raise Refused("say how the price was checked")
    today, new, checked = season.settled.day, latest(prices, season, ticker), None
    if new is None:
        if price is not None:
            raise Refused(f"the supplier has no newer price for {ticker} to compare {price:g} with")
        note = "No newer price yet: the next one is compared with the last sound one."
    else:
        day, close = new
        if price is None:
            raise Refused(f"the supplier says {close:.6g} for {day}: check it, then give --price")
        if not abs(price / close - 1) <= AGREES:
            raise Refused(f"the supplier says {close:.6g} for {day}, not {price:g}: still wrong")
        missed = math.prod(r for _, r in missed_splits(season, ticker, today, splits))
        old = season.closes.get(ticker)
        far = old and far_off(ticker, dict.fromkeys(("open", "high", "low", "close"), close), old / missed)
        ahead = [s[ticker] for d, s in splits.items() if d > today and ticker in s]
        if (far or ahead) and unit is None:
            raise Refused(
                f"{ticker} was {old / missed if old else 0:.6g} and is now {close:.6g}. If its shares were "
                f'split, add the split to {SPLITS.name} first. Then say --unit "{REAL_MOVE}" or '
                f'"{DIVIDED}" (a split still to come is already in this price)'
            )
        if unit == DIVIDED:
            if not ahead:
                raise Refused(f"no split of {ticker} is ahead in {SPLITS.name}")
            close *= math.prod(ahead)
        checked = (day, close)
        note = f"From now on {ticker} counts at {close:.6g} ({day})."
        if missed != 1:
            note = f"The split is counted: {missed:g} new shares for one. {note}"
    after, events = release(season, ticker, today, why, splits, unit, checked)
    return after, events, note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    parser.add_argument("--store", type=Path, default=STORE, help=argparse.SUPPRESS)
    parser.add_argument("--splits", type=Path, default=SPLITS, help=argparse.SUPPRESS)
    one = parser.add_subparsers(dest="command").add_parser("release")
    one.add_argument("ticker")
    one.add_argument("--price", type=float, help="the close you checked")
    one.add_argument("--why", required=True, help="how you checked it; this is published")
    one.add_argument("--unit", choices=(REAL_MOVE, DIVIDED))
    one.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        splits = known_splits(args.splits)
        found = current_ledger(args.data)
        if found is None:
            if args.command:
                raise ValueError("no season to release a name in")
            print("season 2: nothing is published yet, so nothing can be frozen.")
            return 0
        path, events, season = found
        prices = Prices(args.store, splits)
        if args.command != "release":
            text = report(path, events, season, prices)
            print(text or f"season 2: no price is frozen ({path.parent.name}).")
            return 1 if text else 0
        _, new, note = decide(
            season, prices, splits, args.ticker, args.price, args.why, args.unit
        )
        if not args.dry_run:
            append(path, new)
        print(("Not saved, only tried. " if args.dry_run else "Released. ") + note)
        return 0
    except Refused as exc:
        print(f"Refused: {exc}.")
        return 1
    except (LedgerError, OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        print(f"could not run: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())

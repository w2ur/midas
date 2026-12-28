#!/usr/bin/env python3
"""Which prices of Season 2 are frozen, and how a person lets one go.

    .venv/bin/python v2/frozen.py
    .venv/bin/python v2/frozen.py release NVDA --price 12.57 --why "checked on the exchange's site"

The engine freezes a name by itself when its price is missing or looks wrong
(`v2/duel/engine.py`, `far_off` and `sound`). Only a person releases it, once the
price has been checked somewhere else. The release, its price and its reason are
saved in the season's public record.

The price to give is the supplier's, for the day the program names. It must agree
with the supplier's file to 1%: when the two differ, the supplier is still wrong and
the name stays frozen. If the shares were split, write it in `v2/splits.json` first.
Commit and push afterwards: the alert reads what is on `main`.

A split written there that did not happen: if it is not counted yet, take its line out.
If it is, leave the line and add the inverse at the next trading day, so 0.1 for a split
of 10. The program says which of the two it is.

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

try:
    from v2.duel.calendar import SEASON_2
    from v2.duel.cast import ACCOUNTS, CHARACTERS, COMPANIES, MACHINES, is_crypto
    from v2.duel.engine import (
        DIVIDED,
        REAL_MOVE,
        Event,
        Season,
        close_before,
        far_off,
        missed_splits,
        release,
    )
    from v2.duel.ledger import append, parse, replay
    from v2.duel.prices import SPLITS, STORE, Prices, Splits, known_splits
except Exception as exc:  # noqa: BLE001 - Python's own exit code would be 1: "a name is frozen"
    print(f"could not run: {exc!r}")
    sys.exit(2)

DATA = ROOT / "v2" / "data"
AGREES = 0.01


class Refused(Exception):
    """The release is not possible as asked."""


def current_ledger(data: Path) -> tuple[Path, list[Event], Season] | None:
    """The record settled last: a rehearsal stops counting once the season starts.

    Known limit: a rehearsal whose dates run later than the season's hides the season,
    and silences its alert."""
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
            f"  Once checked elsewhere ({ledger.parent.name}): `git pull --ff-only && "
            f'.venv/bin/python v2/frozen.py release {ticker} {price}--why "..." && '
            f'git commit -m "chore(v2): release {ticker}" v2/data v2/splits.json && git push`'
        )
    return "\n".join(lines)


def _far(ticker: str, close: float, last: float) -> bool:
    return bool(far_off(ticker, dict.fromkeys(("open", "high", "low", "close"), close), last))


def _refuse_a_split_that_did_not_happen(
    season: Season, ticker: str, close: float, last: float | None, late: float,
    missed: list[tuple[date, float]],
) -> None:
    """The price is far off with the split, and where it was without it."""
    since = season.close_day.get(ticker)
    if since is None or last is None or not _far(ticker, close, last):
        return
    if missed and not _far(ticker, close, last * late):
        raise Refused(
            f"without the split of {missed[-1][0]} the price has not moved: it did not happen. "
            f"Take it out of {SPLITS.name}"
        )
    counted = [e for e in season.splits if e[0] == ticker and date.fromisoformat(e[1]) > since]
    for _, day in counted:
        ratio = season.splits[ticker, day]
        if not _far(ticker, close, last * ratio):
            after = date.fromisoformat(day) + timedelta(days=1)
            while not SEASON_2.trades(after):
                after += timedelta(days=1)
            raise Refused(
                f"without the split of {day} the price has not moved: it did not happen. It is already "
                f'counted, so add its inverse to {SPLITS.name}: "{after}": {{"{ticker}": {1 / ratio!r}}}, '
                "and release once that day is settled"
            )


def _unit(
    ticker: str, close: float, last: float | None, ahead: float, unit: str | None
) -> str | None:
    """What was said of the price, once it is known to be possible. A price that has
    not moved needs no word about its unit."""
    if ahead == 1 and unit == DIVIDED:
        raise Refused(f"no split of {ticker} is ahead in {SPLITS.name}")
    if last is None:
        return unit
    moved, moved_if_divided = _far(ticker, close, last), _far(ticker, close * ahead, last)
    if unit == DIVIDED and moved_if_divided and not moved:
        raise Refused(f"{ticker} was {last:.6g} and is now {close:.6g}: it has not been divided")
    if unit == REAL_MOVE and ahead != 1 and moved and not moved_if_divided:
        raise Refused(
            f"{ticker} was {last:.6g} and is now {close:.6g}: that is the split to come, "
            f'already in the price. Say --unit "{DIVIDED}"'
        )
    nearer_divided = abs(math.log(close * ahead / last)) < abs(math.log(close / last))
    if unit is None and (moved or nearer_divided):
        raise Refused(
            f"{ticker} was {last:.6g} and is now {close:.6g}. If its shares were split, add the split "
            f'to {SPLITS.name} first. Then say --unit "{REAL_MOVE}" or "{DIVIDED}" (a split still to '
            "come is already in this price)"
        )
    return unit


def decide(
    season: Season, prices: Prices, splits: Splits, ticker: str, price: float | None,
    why: str, unit: str | None,
) -> tuple[Season, list[Event], str]:
    """The release as events, with a sentence saying what it changes."""
    if ticker not in season.frozen:
        raise Refused(f"{ticker} is not frozen")
    if not why.strip():
        raise Refused("say how the price was checked")
    today, new = season.settled.day, latest(prices, season, ticker)
    ahead = math.prod(s[ticker] for d, s in splits.items() if d > today and ticker in s)
    missed = missed_splits(season, ticker, today, splits)
    late = math.prod(r for _, r in missed)
    old = season.closes.get(ticker)
    if new is None:
        if price is not None or unit is not None:
            raise Refused(f"the supplier has no newer price for {ticker}: give neither --price nor --unit")
        checked = (season.close_day[ticker], old / late) if old else None
        note = "No newer price yet: the next one is compared with the last sound one."
    else:
        day, close = new
        if price is None:
            raise Refused(f"the supplier says {close:.6g} for {day}: check it, then give --price")
        if not abs(price / close - 1) <= AGREES:
            raise Refused(f"the supplier says {close:.6g} for {day}, not {price:g}: still wrong")
        # What the price should be near, in the unit of the books once released.
        last = old / late if old else close_before(prices.bar, ticker, day)
        _refuse_a_split_that_did_not_happen(season, ticker, close, last, late, missed)
        unit = _unit(ticker, close, last, ahead, unit)
        if unit == DIVIDED:
            close *= ahead
        checked = (day, close)
        note = f"From now on {ticker} counts at {close:.6g} ({day})."
        if missed:
            note = f"The split is counted: {late:g} new shares for one. {note}"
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
    except Exception as exc:  # noqa: BLE001 - whatever it is, nobody could look
        print(f"could not run: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())

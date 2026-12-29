#!/usr/bin/env python3
"""Which prices of Season 2 are frozen, and how a person lets one go.

    .venv/bin/python v2/frozen.py
    .venv/bin/python v2/frozen.py release NVDA
    .venv/bin/python v2/frozen.py spin-off NVDA --day 2027-02-04 --amount 65

The engine freezes a name by itself when its price is missing or looks wrong
(`v2/duel/engine.py`, `far_off` and `sound`). Only a person releases it, once the
price has been checked somewhere else.

The second command saves nothing. It shows the facts, each way to read the price, what
it does to each book, and the command that confirms it. It cannot know which is right
and does not say. The command to confirm repeats the price found elsewhere (`--price`,
which must agree with the supplier's to 1%: if not, the supplier is still wrong) and
the price the name will count at (`--counts-as`). The release, its price and its reason
go in the season's public record. Commit and push afterwards: the alert reads `main`.

If the shares were split, write it in `v2/splits.json` first. A split written there that
did not happen makes a book jump by its size. If it is not counted yet, take its line
out. If it is, leave the line and add the inverse at the next trading day, so 0.1 for a
split of 10, and release once that day is settled.

The third is for a company that gave its shareholders a part of itself as a new company.
It pays in cash whoever held the name at that day's opening: `--amount` is what one
share received, in dollars, in the shares of that day. It also saves nothing until the
total it shows is typed back (`--total`), with the source of the amount (`--why`). A
credit saved cannot be taken back or corrected. If the name froze, release it first.
Do both before the next score, or that week is published without the credit.

Exit 0: nothing is frozen, or what was asked is saved. 1: a name is frozen, or the
release or the credit is only shown, or refused. 2: could not run, which is never the same thing as healthy.
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from v2.duel.calendar import SEASON_2, Calendar, calendar_of
    from v2.duel.cast import ACCOUNTS, CHARACTERS, COMPANIES, MACHINES, is_crypto
    from v2.duel.engine import (
        DIVIDED,
        REAL_MOVE,
        Event,
        Season,
        missed_splits,
        release,
        spin_off,
        value,
    )
    from v2.duel.ledger import append, parse, replay
    from v2.duel.prices import SPLITS, STORE, Prices, Splits, known_splits
    from v2.duel.record import due
except Exception as exc:  # noqa: BLE001 - Python's own exit code would be 1: "a name is frozen"
    print(f"could not run: {exc!r}")
    sys.exit(2)

DATA = ROOT / "v2" / "data"
AGREES = 0.01
ROUNDING = 1e-5  # prices are shown with six figures


class Refused(Exception):
    """The release or the credit is not possible as asked."""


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


def _calendar(ledger: Path) -> Calendar:
    try:
        return calendar_of(ledger.parent.name)
    except ValueError:  # a folder named otherwise must not silence the season's alert
        return SEASON_2


def _why(events: list[Event], ticker: str) -> str:
    return next(e["why"] for e in reversed(events) if e["kind"] == "freeze" and e["ticker"] == ticker)


def report(ledger: Path, events: list[Event], season: Season, prices: Prices) -> str:
    """One paragraph per frozen name, for the alert. Empty when there is none."""
    over = season.settled and season.settled.day >= _calendar(ledger).end
    lines = []
    for ticker, since in {} if over else season.frozen.items():
        holders = [
            {**CHARACTERS, **MACHINES}[a] for a in ACCOUNTS if ticker in season.books[a].positions
        ]
        sound = (
            f"{season.closes[ticker]:.6g} on {season.close_day[ticker]}"
            if ticker in season.closes else "none this season"
        )
        new = latest(prices, season, ticker) if season.settled else None
        lines.append(
            f"- **{COMPANIES[ticker]} (`{ticker}`)**, frozen since {since}: {_why(events, ticker)}.\n"
            f"  Last sound price: {sound}. The supplier now says: "
            + (f"{new[1]:.6g} for {new[0]}" if new else "nothing newer") + ".\n"
            f"  Held by: {', '.join(holders) or 'nobody'}.\n"
            f"  See what a release would do ({ledger.parent.name}): "
            f"`git pull --ff-only && .venv/bin/python v2/frozen.py release {ticker}`\n"
            f"  Once released: `git commit -m \"chore(v2): release {ticker}\" v2/data v2/splits.json && git push`\n"
            "  Push it before the next US close (16:00 in New York): a session that has begun cannot be "
            "published once the ledger has changed."
        )
    return "\n".join(lines)


class Reading(NamedTuple):
    """One way to understand the supplier's price, and what the name then counts at."""

    unit: str | None  # None when there is only one way
    counts: float
    said: str


def readings(
    season: Season, splits: Splits, ticker: str, new: tuple[date, float] | None
) -> list[Reading]:
    """Every price the name could count at, in the shares the books hold once released.

    A price is in the shares of its own day. A split after that day may already be in
    it, or not: nothing here can tell, so both are given.
    """
    today = season.settled.day
    if new is None:
        if ticker not in season.closes:
            raise Refused(f"{ticker} has no price at all yet: wait for one")
        late = math.prod(r for _, r in missed_splits(season, ticker, today, splits))
        return [Reading(None, season.closes[ticker] / late, "the last sound price is kept")]
    day, close = new
    after = [(d, splits[d][ticker]) for d in sorted(splits) if d > day and ticker in splits[d]]
    close /= math.prod(r for d, r in after if d <= today)
    first = "the price is in the shares of its own day"
    if not after:
        return [Reading(None, close, first)]
    found = [Reading(REAL_MOVE, close, first)]
    for n, (d, ratio) in enumerate(after, 1):
        close *= ratio
        found.append(Reading(DIVIDED, close, f"the price is already divided for the split of {d}"
                             + (" and those before it" if n > 1 else "")))
    return found


def let_go(
    season: Season, splits: Splits, ticker: str, new: tuple[date, float] | None,
    counts: float, why: str,
) -> tuple[Season, list[Event]]:
    day = new[0] if new else season.close_day[ticker]
    return release(season, ticker, season.settled.day, why, splits, checked=(day, counts))


def show(
    season: Season, events: list[Event], splits: Splits, ticker: str,
    new: tuple[date, float] | None,
) -> str:
    """The facts, and what each reading would do. It does not say which one is true."""
    today = season.settled.day
    lines = [f"{COMPANIES[ticker]} ({ticker}), frozen since {season.frozen[ticker]}: {_why(events, ticker)}."]
    if ticker in season.closes:
        lines.append(f"Last sound price: {season.closes[ticker]:.6g} on {season.close_day[ticker]}, "
                     "in the shares now in the books.")
    lines.append("The supplier's price: " + (f"{new[1]:.6g} for {new[0]}." if new else "nothing newer."))
    since = season.close_day.get(ticker, today) - timedelta(days=10)
    near = [(d, splits[d][ticker]) for d in sorted(splits) if d >= since and ticker in splits[d]]
    missed = [d for d, _ in missed_splits(season, ticker, today, splits)]
    for d, ratio in near:
        state = (
            "to come" if d > today else "counted by this release" if d in missed
            else "already counted" if (ticker, str(d)) in season.splits else "not counted"
        )
        lines.append(f"Split: {ratio:g} for 1 on {d}, {state}.")
    if not near:
        lines.append(f"Split: none near that day in {SPLITS.name}. If there was one, add it first.")
    lines.append("If the company gave its shareholders a part of itself, release it first, "
                 "then credit them: `v2/frozen.py spin-off --help`.")
    price = f" --price {new[1]:.6g}" if new else ""
    for n, reading in enumerate(readings(season, splits, ticker, new), 1):
        after, _ = let_go(season, splits, ticker, new, reading.counts, "a look")
        lines += ["", f"{n}. If {reading.said}, {ticker} counts at {reading.counts:.6g}:"]
        holders = [a for a in ACCOUNTS if ticker in season.books[a].positions]
        for a in holders:
            was, now = (value(s.books[a], s.closes) for s in (season, after))
            lines.append(f"   {({**CHARACTERS, **MACHINES})[a]}: {was:,.6g} -> {now:,.6g}")
        if not holders:
            lines.append("   Nobody holds it.")
        unit = f' --unit "{reading.unit}"' if reading.unit else ""
        lines.append(f"   .venv/bin/python v2/frozen.py release {ticker}{price}{unit}"
                     f' --counts-as {reading.counts:.6g} --why "..."')
    return "\n".join([*lines, "", "Nothing is saved. Check the price and the splits elsewhere, then type one."])


def confirm(
    season: Season, splits: Splits, ticker: str, new: tuple[date, float] | None,
    price: float | None, unit: str | None, counts: float, why: str,
) -> list[Event]:
    """The release, if every number typed is the one the choice made gives."""
    if not why.strip():
        raise Refused("say how the price was checked, with --why")
    if new is None and price is not None:
        raise Refused(f"the supplier has no newer price for {ticker} to compare {price:g} with")
    if new and price is None:
        raise Refused(f"the supplier says {new[1]:.6g} for {new[0]}: check it, then give --price")
    if new and not abs(price / new[1] - 1) <= AGREES:
        raise Refused(f"the supplier says {new[1]:.6g} for {new[0]}, not {price:g}: still wrong")
    found = readings(season, splits, ticker, new)
    if unit is None and len(found) > 1:
        raise Refused("there are several readings: say which one with --unit")
    if unit == DIVIDED and len(found) == 1:
        raise Refused(f"no split of {ticker} comes after that price in {SPLITS.name}")
    if len(found) > 1:
        found = [f for f in found if f.unit == unit]
    for reading in found:
        if math.isclose(counts, reading.counts, rel_tol=ROUNDING):
            return let_go(season, splits, ticker, new, reading.counts, why)[1]
    given = " or ".join(f"{f.counts:.6g}" for f in found)
    raise Refused(f"read that way, {ticker} counts at {given}, not {counts:g}")


def credit(
    season: Season, ticker: str, day: date, amount: float, total: float | None, why: str
) -> tuple[list[Event], str]:
    """What to save for a spin-off, nothing if `total` is not given, and what to say."""
    if total is not None and not why.strip():
        raise Refused("say where the amount comes from, with --why")
    try:
        after, events = spin_off(season, ticker, day, amount, why)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    event = events[0]
    due = f"{math.fsum(event['credits'].values()):.2f}".removesuffix(".00")
    lines = [f"{COMPANIES[ticker]} ({ticker}), spin-off of {day}: {amount:.6g} dollars a share, no fee."]
    for a, paid in event["credits"].items():
        was, now = (value(s.books[a], s.closes) for s in (season, after))
        lines.append(f"   {({**CHARACTERS, **MACHINES})[a]}: {event['shares'][a]:.6g} shares x "
                     f"{amount:.6g} = {paid:,.6g}; book {was:,.6g} -> {now:,.6g}")
    lines.append(f"It counts {event['counts']}, after {event['after']}. No published week changes.")
    lines += [f"Already credited for {ticker}: {paid:.6g} dollars a share on {on}."
              for (name, on), paid in season.spun_off.items() if name == ticker]
    if total is None:
        return [], "\n".join([
            *lines, "", "Nothing is saved, and once saved it cannot be corrected. Check the day and "
            "the amount elsewhere, then type:",
            f"   .venv/bin/python v2/frozen.py spin-off {ticker} --day {day} --amount {amount!r}"
            f' --total {due} --why "..."',
        ])
    if not abs(total - float(due)) < 0.005:
        raise Refused(f"the credits add up to {due}, not {total:g}")
    return events, "\n".join(["Credited.", *lines])


def not_during_a_session(path: Path, now: datetime) -> None:
    """A session works on the ledger as it was when it began, and publishes hours later if
    it needs its retries. A release saved in between would make it impossible to publish."""
    session = due(_calendar(path), now)
    if session and not (path.parent / "sessions" / f"{session}.json").exists():
        raise Refused(
            f"the session of {session} is being played, or will be. Try again once it is published "
            "(git pull), or after 13:30 UTC the next day")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    parser.add_argument("--store", type=Path, default=STORE, help=argparse.SUPPRESS)
    parser.add_argument("--splits", type=Path, default=SPLITS, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command")
    two = commands.add_parser("spin-off")
    two.add_argument("ticker")
    two.add_argument("--day", type=date.fromisoformat, required=True, help="the first day without that part")
    two.add_argument("--amount", type=float, required=True, help="dollars for one share, in the shares of that day")
    two.add_argument("--why", default="", help="the source of the amount; this is published")
    two.add_argument("--total", type=float, help="the sum of the credits; saves them")
    one = commands.add_parser("release")
    one.add_argument("ticker")
    one.add_argument("--price", type=float, help="the close you checked")
    one.add_argument("--why", default="", help="how you checked it; this is published")
    one.add_argument("--unit", choices=(REAL_MOVE, DIVIDED))
    one.add_argument("--counts-as", type=float, help="the price the name will count at; saves the release")
    args = parser.parse_args(argv)
    try:
        splits = known_splits(args.splits)
        found = current_ledger(args.data)
        if found is None:
            if args.command:
                raise ValueError("no season is published yet")
            print("season 2: nothing is published yet, so nothing can be frozen.")
            return 0
        path, events, season = found
        prices = Prices(args.store, splits)
        if args.command:
            not_during_a_session(path, datetime.now(UTC))
        if args.command == "spin-off":
            new, said = credit(season, args.ticker, args.day, args.amount, args.total, args.why)
            if new:
                append(path, new)
            print(said)
            return 0 if new else 1
        if args.command != "release":
            text = report(path, events, season, prices)
            print(text or f"season 2: no price is frozen ({path.parent.name}).")
            return 1 if text else 0
        ticker = args.ticker
        if ticker not in season.frozen:
            raise Refused(f"{ticker} is not frozen")
        new = latest(prices, season, ticker)
        if args.counts_as is None:
            print(show(season, events, splits, ticker, new))
            return 1
        append(path, confirm(
            season, splits, ticker, new, args.price, args.unit, args.counts_as, args.why))
        print(f"Released: {ticker} counts at {args.counts_as:g}.")
        return 0
    except Refused as exc:
        print(f"Refused: {exc}.")
        return 1
    except Exception as exc:  # noqa: BLE001 - whatever it is, nobody could look
        print(f"could not run: {exc!r}")
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""When sessions are held, when prices are complete and when an order fills.

The engine advances by *steps*. A step is one day of prices, or half of one:

- on an ordinary day, stocks and cryptocurrencies settle together, once the
  cryptocurrency day is complete (the next midnight UTC);
- on a session day the stock half settles at the US close, before the session,
  and the cryptocurrency half at midnight, after it. The session cannot see the
  second half, and neither can that evening's score.

The order of steps depends on the calendar alone, never on when the program
runs, so a late retry cannot change a result.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from v2.duel.cast import is_crypto

NEW_YORK = ZoneInfo("America/New_York")
#: A session not saved by this time on the following day is lost.
RETRY_DEADLINE = time(13, 30)
ONE_DAY = timedelta(days=1)
#: Weekdays when US markets are closed, from January 2027 to the end of the season.
CLOSURES = frozenset(
    {date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26)}
)


class Step(NamedTuple):
    day: date
    part: str  # "all", or on a session day "stocks" then "crypto"

    @property
    def covers(self) -> tuple[str, ...]:
        return ("crypto", "stocks") if self.part == "all" else (self.part,)

    @property
    def key(self) -> str:
        return f"{self.day} {self.part}"


@dataclass(frozen=True)
class Calendar:
    eve: date  # the first day settled: the first session reads its closes
    start: date
    end: date
    sessions: tuple[date, ...]
    score_days: tuple[date, ...]
    closures: frozenset[date] = frozenset()

    def steps(self) -> Iterator[Step]:
        """Every step of the season. The last session's cryptocurrency half is
        left out: nobody trades or is counted after it."""
        day = self.eve
        while day <= self.end:
            if day in self.sessions:
                yield Step(day, "stocks")
                if day == self.end:
                    return
                yield Step(day, "crypto")
            else:
                yield Step(day, "all")
            day += ONE_DAY

    def complete_at(self, step: Step) -> datetime:
        if step.part == "stocks":
            return datetime.combine(step.day, time(16), NEW_YORK).astimezone(UTC)
        return datetime.combine(step.day + ONE_DAY, time(0), UTC)

    def trades(self, day: date) -> bool:
        """Is the US stock market open that day?"""
        return day.weekday() < 5 and day not in self.closures

    def fill_day(self, ticker: str, saved_at: datetime) -> date:
        """The day whose opening is the first one after the order was saved."""
        if is_crypto(ticker):
            return saved_at.astimezone(UTC).date() + ONE_DAY
        day = saved_at.astimezone(NEW_YORK).date()
        while (
            not self.trades(day)
            or datetime.combine(day, time(9, 30), NEW_YORK) <= saved_at
        ):
            day += ONE_DAY
        return day

    def next_session(self, day: date) -> date | None:
        return next((s for s in self.sessions if s > day), None)

    def deadline(self, session: date) -> datetime:
        return datetime.combine(session + ONE_DAY, RETRY_DEADLINE, UTC)

    def week(self, day: date) -> int:
        return (day - self.start).days // 7 + 1

    def machines_rest(self, session: date) -> bool:
        """On a Monday when US markets are closed, the machines wait."""
        return session.weekday() == 0 and session in self.closures


def _weeks(start: date, weeks: int) -> Calendar:
    sessions = tuple(
        start + timedelta(days=7 * week + offset)
        for week in range(weeks)
        for offset in (0, 2, 4)
    )
    return Calendar(
        eve=start - ONE_DAY,
        start=start,
        end=sessions[-1],
        sessions=sessions,
        score_days=sessions[2::3],
        closures=frozenset(d for d in CLOSURES if start <= d <= sessions[-1]),
    )


SEASON_2 = _weeks(date(2027, 2, 1), 10)


def calendar_of(season: str) -> Calendar:
    """`season-2`, or a rehearsal: `rehearsal-2027-01-18-2w`, two weeks from a Monday.
    The name is also the folder under `v2/data/`."""
    if season == "season-2":
        return SEASON_2
    named = re.fullmatch(r"rehearsal-(\d{4}-\d\d-\d\d)-([1-9])w", season)
    if not named or (start := date.fromisoformat(named[1])).weekday():
        raise ValueError(f"{season!r} is not a season")
    return _weeks(start, int(named[2]))

"""A season on flat prices, so that every expected number can be done by hand."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from v2.duel.calendar import SEASON_2
from v2.duel.cast import UNIVERSE, is_crypto
from v2.duel.engine import open_season, settle, settle_for_session, submit, value

FLAT = 100.0


def day(text: str) -> date:
    return date.fromisoformat(f"2027-{text}")


def evening(d: date) -> datetime:
    """The usual time of a session: 21:50 UTC."""
    return datetime.combine(d, time(21, 50), UTC)


class World:
    """Everything costs 100 dollars every day, except what a test changes."""

    def __init__(self, calendar=SEASON_2) -> None:
        self.cal = calendar
        self.changed: dict[tuple[str, date], dict | None] = {}
        self.from_day: dict[str, list[tuple[date, float]]] = {}
        self.splits: dict[date, dict[str, float]] = {}
        self.season, self.events = open_season(calendar)

    # -- prices --

    def price(self, ticker, d, open=None, high=None, low=None, close=None):
        """One day's prices for one name; what is not given stays consistent."""
        open = FLAT if open is None else open
        close = open if close is None else close
        low = min(open, close) if low is None else low
        high = max(open, close) if high is None else high
        self.changed[ticker, day(d)] = dict(open=open, high=high, low=low, close=close)

    def missing(self, ticker, d):
        self.changed[ticker, day(d)] = None

    def level(self, ticker, since, price):
        """From that day on, a flat price other than 100."""
        self.from_day.setdefault(ticker, []).append((day(since), price))

    def bars(self, ticker, d):
        if (ticker, d) in self.changed:
            return self.changed[ticker, d]
        if not is_crypto(ticker) and not self.cal.trades(d):
            return None
        p = FLAT
        for since, level in self.from_day.get(ticker, []):
            p = level if d >= since else p
        return dict(open=p, high=p, low=p, close=p)

    # -- play --

    def keep(self, result):
        self.season, new = result
        self.events += new
        return new

    def until(self, now: datetime):
        return self.keep(settle(self.season, self.cal, self.bars, now, self.splits))

    def play(self, account, session, *orders, at: datetime | None = None):
        """Settle up to the session, then save this character's orders."""
        d = day(session)
        at = at or evening(d)
        self.keep(settle_for_session(self.season, self.cal, self.bars, d, at, self.splits))
        return self.keep(
            submit(self.season, self.cal, account, d, at, {"orders": list(orders)})
        )

    def evening(self, d):
        return self.until(evening(day(d)))

    def midnight(self, d):
        """Settle that whole day, cryptocurrencies included."""
        return self.until(datetime.combine(day(d) + timedelta(days=1), time(0), UTC))

    # -- look --

    def book(self, account):
        return self.season.books[account]

    def worth(self, account):
        return value(self.season.books[account], self.season.closes)

    def fills(self, account):
        return [
            (e["day"][5:], e["side"], e["ticker"], e["price"], e["cause"])
            for e in self.events
            if e["kind"] == "fill" and e["account"] == account
        ]

    def refusals(self, account):
        return [e["reason"] for e in self.events if e["kind"] == "refuse" and e["account"] == account]


def buy(ticker, usd, stop, limit=None):
    return dict(action="BUY", ticker=ticker, usd=usd, stop=stop, limit=limit, why="")


def sell(ticker):
    return dict(action="SELL", ticker=ticker)


def move(ticker, stop):
    return dict(action="MOVE_STOP", ticker=ticker, new_stop=stop)


__all__ = ["FLAT", "UNIVERSE", "World", "buy", "day", "evening", "move", "sell"]

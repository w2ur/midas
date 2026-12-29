"""The engine of Season 2: orders in, saved events out.

Everything that happens is an *event*, a plain dict. `apply` is the only
function that changes a season, and it reads nothing but the event, so replaying
the saved events rebuilds every book without a single price file. That is how a
fill price is "saved once and never recalculated": after it is written, nothing
in this module looks at that day's prices again.

`settle`, `submit` and `run_machines` decide. They work on a copy and return
`(season, events)`; the caller saves the events (`v2.duel.ledger`).

Order of one day, for one account (rules 2 to 6 of `v2/RULES.md`):

1. at the opening: protective prices moved at the last session take effect;
   ordered sales; protective sales the opening jumped below; purchases, in the
   order given; then any purchase that opened below its own protective price;
2. during the day: waiting purchases, then protective sales.

Cryptocurrencies open at midnight UTC and stocks afterwards. On a session day
the stock half must settle first (`v2.duel.calendar`), before anyone knows what
midnight did to the purse. A stock purchase whose cash depends on it is put on
hold, at its saved price, and decided with the cryptocurrency half.
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from v2.duel.calendar import SEASON_2, Calendar, Step
from v2.duel.cast import (
    ACCOUNTS,
    CHARACTERS,
    DUELS,
    LISTS,
    MACHINES,
    UNIVERSE,
    is_crypto,
)

CAPITAL = 10_000.0
MAX_HOLDINGS = 5
MAX_WEIGHT = 0.40
STOP_NEAREST, STOP_FARTHEST = 0.98, 0.70
MACHINE_INVESTS = 0.995
#: Fees: a share of the amount, with a minimum in dollars for stocks and funds.
FEE_STOCK, FEE_LEAST, FEE_CRYPTO = 0.0005, 1.0, 0.004
MOMENTUM_NAMES, MOMENTUM_DAYS, AVERAGE_DAYS, COIN_NAMES = 3, 21, 200, 5
COIN_SEED = "midas-season-2-week-{week}"
FORFEIT_SEED = "midas-season-2-week-{week}-{place}"
#: More absent prices than this among the names still trading, and the day has
#: not fully arrived. One is always allowed: there are only 8 cryptocurrencies.
MOST_ABSENT = 0.10
#: How many times its last sound close, up or down, one of a day's four prices may
#: reach. At or beyond it the name is frozen until a person has checked. Between
#: 2024 and 2026 our 61 stocks did it on 7 days, by honest news every time, and our
#: 8 cryptocurrencies on one, 10 October 2025. A split of 3 for 2 or more does it.
LIMIT_STOCK, LIMIT_CRYPTO = 1.4, 2.0
#: The supplier takes the opening and the day's lowest and highest prices from
#: different counts, so an opening can sit just outside them: 33 times among our names
#: from April to August 2026, by 0.44% at most. Up to this share, it is not wrong.
SLIGHT = 0.01
#: A refused order is kept whole up to this length, once written as JSON.
LONGEST_ORDER = 4000
#: Rounding slack, relative to the amounts compared. Never a tolerance on a rule.
EPS = 1e-9
#: A machine does not trade a difference smaller than one cent.
CENT = 0.01

Event = dict[str, Any]
Bars = Callable[[str, date], Mapping[str, float] | None]


class PricesNotReady(RuntimeError):
    """Too many prices of the day are missing: it has not fully arrived, wait."""


class SessionRefused(RuntimeError):
    """The session itself cannot be saved (already saved, too late, too early)."""


class LedgerError(RuntimeError):
    """A saved event does not fit the ones before it."""


# --- state --------------------------------------------------------------------


@dataclass
class Position:
    shares: float
    cost: float  # average price paid, for display only
    stop: float | None


@dataclass(frozen=True)
class Hold:
    """A stock purchase whose price is known but whose cash depends on midnight."""

    price: float
    since_midnight: float  # cash gained or spent between midnight and this purchase
    low: float  # that day's lowest price, for a protective sale the same day
    at_opening: bool
    #: Should it fill, at last closes? Only decides whether the evening's orders
    #: count it as pending; what fills is always decided on real prices.
    likely: bool


@dataclass(frozen=True)
class Order:
    id: str
    action: str  # BUY, SELL or MOVE_STOP
    ticker: str
    day: date  # the day whose opening it is for
    usd: float | None = None
    stop: float | None = None
    limit: float | None = None
    expires: date | None = None
    why: str = ""
    hold: Hold | None = None


@dataclass(frozen=True)
class Plan:
    """A machine's choice, carried out at one opening."""

    id: str
    day: date
    wanted: tuple[str, ...]
    only_if_changed: bool


@dataclass
class Book:
    cash: float
    night_cash: float  # cash at the last midnight, for cryptocurrency purchases
    counted: float  # value at the last weekly count
    positions: dict[str, Position] = field(default_factory=dict)
    orders: list[Order] = field(default_factory=list)
    plans: list[Plan] = field(default_factory=list)
    session: date | None = None
    acted_week: int = 0


@dataclass
class Season:
    capital: float = 0.0
    books: dict[str, Book] = field(default_factory=dict)
    closes: dict[str, float] = field(default_factory=dict)  # last sound prices
    close_day: dict[str, date] = field(default_factory=dict)
    frozen: dict[str, date] = field(default_factory=dict)
    #: Checked by hand and not priced since, with the unit stated then, if any.
    released: dict[str, str | None] = field(default_factory=dict)
    splits: dict[tuple[str, str], float] = field(default_factory=dict)  # done
    spun_off: dict[tuple[str, str], float] = field(default_factory=dict)  # credited
    #: Day settled -> account -> stock -> shares held once it was over, so at the next
    #: day's opening. A split of that day or before is in them, even if found late.
    nights: dict[date, dict[str, dict[str, float]]] = field(default_factory=dict)
    settled: Step | None = None
    scores: list[Event] = field(default_factory=list)
    ids: set[str] = field(default_factory=set)


def value(book: Book, closes: Mapping[str, float]) -> float:
    return book.cash + sum(p.shares * closes[t] for t, p in book.positions.items())


def fee_on(ticker: str, amount: float) -> float:
    return amount * FEE_CRYPTO if is_crypto(ticker) else max(FEE_LEAST, amount * FEE_STOCK)


def sale_fee(ticker: str, amount: float) -> float:
    """The same fee, capped so that a sale never costs more than it brings in."""
    return min(amount, fee_on(ticker, amount))


def percent(now: float, before: float) -> float:
    return round((now / before - 1) * 100, 2) + 0.0  # + 0.0: never "-0.00"


# --- apply: the only way a season changes -------------------------------------


def apply(season: Season, event: Event) -> None:
    """Change `season` by one saved event. Reads no price but the event's own."""
    kind = event["kind"]
    if (new := event.get("id")) is not None and kind in ("order", "plan", "fill"):
        key = f"{kind}:{new}"
        if key in season.ids:
            raise LedgerError(f"{key} is saved twice")
        season.ids.add(key)
    book = season.books[event["account"]] if "account" in event else None

    if kind == "open":
        if season.books:
            raise LedgerError("the season is opened twice")
        season.capital = event["capital"]
        season.books = {
            a: Book(event["capital"], event["capital"], event["capital"])
            for a in event["accounts"]
        }
    elif kind == "split":
        done = (event["ticker"], event["day"])
        if done in season.splits:
            raise LedgerError(f"the split of {done[0]} on {done[1]} is counted twice")
        season.splits[done] = event["ratio"]
        _apply_split(season, event["ticker"], event["ratio"])
        for night, books in season.nights.items():
            if night >= date.fromisoformat(event["day"]):
                for shares in books.values():
                    if event["ticker"] in shares:
                        shares[event["ticker"]] *= event["ratio"]
    elif kind == "spin-off":
        done = (event["ticker"], event["day"])
        if done in season.spun_off:
            raise LedgerError(f"the spin-off of {done[0]} on {done[1]} is counted twice")
        on = date.fromisoformat(event["day"])
        if event != _spin_off(season, done[0], on, event["amount"], event["why"]):
            raise LedgerError(f"the spin-off of {done[0]} on {done[1]} does not add up")
        season.spun_off[done] = event["amount"]
        for account, credit in event["credits"].items():
            season.books[account].cash += credit
            # On a session evening, that day's midnight is not settled but is not after
            # this credit either: the cash is there from the next one.
            if season.settled.part != "stocks":
                season.books[account].night_cash += credit
    elif kind == "freeze":
        season.frozen[event["ticker"]] = date.fromisoformat(event["day"])
    elif kind == "release":
        del season.frozen[event["ticker"]]
        season.released[event["ticker"]] = event.get("unit")
        if "price" in event:
            season.closes[event["ticker"]] = event["price"]
            season.close_day[event["ticker"]] = date.fromisoformat(event["priced"])
    elif kind == "session":
        session = date.fromisoformat(event["day"])
        if book.session and session <= book.session:
            raise LedgerError(f"{event['account']} already played {book.session}")
        book.session = session
    elif kind == "order":
        book.orders.append(
            Order(
                id=event["id"],
                action=event["action"],
                ticker=event["ticker"],
                day=date.fromisoformat(event["day"]),
                usd=event.get("usd"),
                stop=event.get("stop"),
                limit=event.get("limit"),
                expires=_day(event.get("expires")),
                why=event.get("why", ""),
            )
        )
    elif kind == "plan":
        book.plans.append(
            Plan(
                event["id"],
                date.fromisoformat(event["day"]),
                tuple(event["wanted"]),
                event["only_if_changed"],
            )
        )
        book.acted_week = event["week"]
    elif kind == "plan-done":
        book.plans = [p for p in book.plans if p.id != event["id"]]
    elif kind in ("refuse", "expire"):
        book.orders = [o for o in book.orders if o.id != event["id"]]
    elif kind == "hold":
        hold = Hold(
            event["price"], event["since_midnight"], event["low"], event["at_opening"],
            event["likely"],
        )
        book.orders = [
            replace(o, hold=hold, expires=None) if o.id == event["id"] else o
            for o in book.orders
        ]
    elif kind == "stop":
        book.positions[event["ticker"]].stop = event["stop"]
        book.orders = [o for o in book.orders if o.id != event["id"]]
    elif kind == "fill":
        _apply_fill(book, event)
    elif kind == "close":
        day, last = date.fromisoformat(event["day"]), season.settled
        second_half = (last and last.part, event["part"]) == ("stocks", "crypto")
        if last and (day < last.day or (day == last.day and not second_half)):
            raise LedgerError(f"{day} {event['part']} is settled twice")
        # Worked out before a freeze or a release saved since: a name would end up
        # neither frozen nor priced, or both.
        for crypto in {is_crypto(t) for t in event["closes"]}:
            names = {t for t in UNIVERSE if is_crypto(t) == crypto and t not in season.frozen}
            if odd := names ^ {t for t in event["closes"] if is_crypto(t) == crypto}:
                raise LedgerError(f"{day} was worked out before {sorted(odd)} froze or was released")
        season.closes.update(event["closes"])
        for t in event["closes"]:
            season.released.pop(t, None)
        season.close_day.update(dict.fromkeys(event["closes"], day))
        season.settled = Step(day, event["part"])
        season.nights[day] = {
            a: {t: p.shares for t, p in b.positions.items() if not is_crypto(t)}
            for a, b in season.books.items()
        }
        if event["part"] != "stocks":
            for b in season.books.values():
                b.night_cash = b.cash
    elif kind == "score":
        if event != _score(season, event["day"], event["week"]):
            raise LedgerError(f"the score of week {event['week']} does not add up")
        season.scores.append(event)
        for a, b in season.books.items():
            b.counted = event["values"][a]
    else:
        raise LedgerError(f"unknown event {kind!r}")


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _close_to(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=EPS, abs_tol=1e-6)


def _apply_fill(book: Book, e: Event) -> None:
    t, shares, amount, fee = e["ticker"], e["shares"], e["amount"], e["fee"]
    if not _close_to(shares * e["price"], amount) or min(shares, amount, fee) < 0:
        raise LedgerError(f"fill {e['id']}: shares times price is not the amount")
    held = book.positions.get(t)
    if e["side"] == "BUY":
        expected = fee_on(t, amount)
        book.cash -= amount + fee
        had = held or Position(0.0, 0.0, None)
        total = had.shares + shares
        cost = (had.shares * had.cost + amount) / total
        book.positions[t] = Position(total, cost, e["stop"])
    else:
        expected = sale_fee(t, amount)
        if held is None or shares > held.shares * (1 + EPS):
            raise LedgerError(f"fill {e['id']}: sells more {t} than is held")
        book.cash += amount - fee
        if e.get("partial"):
            held.shares -= shares
        else:
            del book.positions[t]
    if not _close_to(fee, expected):
        raise LedgerError(f"fill {e['id']}: wrong fee")
    if book.cash < -1e-6:
        raise LedgerError(f"fill {e['id']}: cash below zero")
    book.cash = max(book.cash, 0.0)
    book.orders = [o for o in book.orders if o.id != e["id"]]


def _apply_split(season: Season, t: str, ratio: float) -> None:
    if t in season.closes:
        season.closes[t] /= ratio
    for book in season.books.values():
        if p := book.positions.get(t):
            p.shares *= ratio
            p.cost /= ratio
            p.stop = p.stop / ratio if p.stop else p.stop
        book.orders = [
            replace(
                o,
                stop=o.stop / ratio if o.stop else o.stop,
                limit=o.limit / ratio if o.limit else o.limit,
            )
            if o.ticker == t
            else o
            for o in book.orders
        ]


# --- the writer: collects events while applying them --------------------------


class _Work:
    def __init__(self, season: Season) -> None:
        self.season = deepcopy(season)
        self.events: list[Event] = []

    def emit(self, kind: str, **fields: Any) -> None:
        event = {"kind": kind, **fields}
        apply(self.season, event)
        self.events.append(event)

    @property
    def result(self) -> tuple[Season, list[Event]]:
        return self.season, self.events


def open_season(cal: Calendar, capital: float = CAPITAL) -> tuple[Season, list[Event]]:
    work = _Work(Season())
    work.emit(
        "open", day=str(cal.start), capital=capital, accounts=list(ACCOUNTS)
    )
    return work.result


def freeze(season: Season, ticker: str, day: date, why: str) -> tuple[Season, list[Event]]:
    """Stop a name whose price looks wrong, before settling `day`."""
    work = _Work(season)
    if ticker not in season.frozen:
        work.emit("freeze", day=str(day), ticker=ticker, why=why)
    return work.result


DIVIDED, REAL_MOVE = "already divided", "real move"


def release(
    season: Season,
    ticker: str,
    day: date,
    why: str,
    splits: Mapping[date, Mapping[str, float]] | None = None,
    unit: str | None = None,
    checked: tuple[date, float] | None = None,
) -> tuple[Season, list[Event]]:
    """Let a checked name trade again, from the next step to settle.

    `day` is the last day settled. `checked` is the day and the close a person
    confirmed, in the unit of the books: it becomes the name's last sound price.
    Without it the next price is compared with the old one, and freezes the name
    again if it is still far away.

    A split already past that nobody knew of is counted here, once, if `splits`
    now holds it: the shares are multiplied before the price is looked at.

    While one of the `splits` is ahead for it, say what its price is: "already
    divided", or a "real move" in the old unit. Forgetting `splits` loses nothing:
    if the unit is then in doubt, settling freezes the name again. With a `checked`
    price the unit may be left out: the supplier's own file then tells it.
    """
    if ticker not in season.frozen:
        raise ValueError(f"{ticker} is not frozen")
    ahead = any(d > day and ticker in s for d, s in (splits or {}).items())
    if unit not in (DIVIDED, REAL_MOVE) and ((ahead and not checked) or unit is not None):
        raise ValueError(f"{ticker}: is its price {DIVIDED!r} or a {REAL_MOVE!r}?")
    if checked and (_number(checked[1]) is None or checked[0] > day):
        raise ValueError(f"{ticker}: {checked[1]} on {checked[0]} is not a checked price")
    work = _Work(season)
    for d, ratio in missed_splits(season, ticker, day, splits or {}):
        work.emit("split", day=str(d), ticker=ticker, ratio=ratio)
    more: Event = {"unit": unit} if unit else {}
    if checked:
        more |= {"price": float(checked[1]), "priced": str(checked[0])}
    work.emit("release", day=str(day), ticker=ticker, why=why, **more)
    return work.result


def missed_splits(
    season: Season, ticker: str, day: date, splits: Mapping[date, Mapping[str, float]]
) -> list[tuple[date, float]]:
    """The splits of `ticker` up to `day`, since its last sound price, not counted.

    Known limit: a split too small to freeze the name (under 1.4 for one) that is
    written down after its day is not in this list, and cannot be repaired. The name
    has been priced since, and its shares stay as they were."""
    since = season.close_day.get(ticker, day)
    return [
        (d, splits[d][ticker]) for d in sorted(splits)
        if since < d <= day and ticker in splits[d] and (ticker, str(d)) not in season.splits
    ]


def spin_off(
    season: Season, ticker: str, day: date, amount: float, why: str, cal: Calendar = SEASON_2
) -> tuple[Season, list[Event]]:
    """Pay whoever held `ticker` at the opening of `day`, in cash and without a fee, for
    the part of the company its shareholders received then: `amount` dollars for each
    share, in the shares of that day.

    It is worked out from the books as they were that morning, so it reaches a holder
    who has sold since. It counts from now: no day settled and no score is changed.
    A second part given the same day must be in the same amount.
    """
    if is_crypto(ticker) or ticker not in UNIVERSE:
        raise ValueError(f"{ticker} is not a stock of the season")
    if not cal.trades(day):
        raise ValueError(f"the market is closed on {day}")
    if (ticker, str(day)) in season.spun_off:
        raise ValueError(f"the spin-off of {ticker} on {day} is already credited")
    if season.settled and season.settled.day >= cal.end:
        raise ValueError("the season is over: no day is left to count it")
    work = _Work(season)
    event = _spin_off(season, ticker, day, amount, why)
    work.emit(event.pop("kind"), **event)
    return work.result


def _spin_off(season: Season, ticker: str, day: date, amount: float, why: str) -> Event:
    if not season.settled or season.settled.day < day:
        raise ValueError(f"{day} is not settled yet")
    if (_number(amount) or 0) <= 0:
        raise ValueError(f"{amount} is not an amount for one share")
    split = season.splits.get((ticker, str(day)), 1.0)
    night = season.nights.get(day - timedelta(days=1), {})
    shares = {a: held[ticker] * split for a, held in night.items() if ticker in held}
    if not shares:
        raise ValueError(f"nobody held {ticker} at the opening of {day}")
    if season.close_day[ticker] < day:
        # Its price still holds the part that left: the credit would count it twice.
        raise ValueError(
            f"{ticker} still counts at its price of {season.close_day[ticker]}, "
            "before the spin-off: release it first"
        )
    return {
        "kind": "spin-off", "day": str(day), "ticker": ticker, "amount": float(amount),
        "why": why, "shares": shares, "credits": {a: n * amount for a, n in shares.items()},
        "after": season.settled.key, "counts": "on the next day settled",
    }


# --- settling days ------------------------------------------------------------


def sound(bar: Mapping[str, float] | None) -> bool:
    """A complete bar that does not contradict itself.

    It cannot see a price that is only far from the day before: `far_off` does.
    """
    if bar is None:
        return False
    try:
        o, h, low, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
    except (KeyError, TypeError, ValueError):
        return False
    if not all(math.isfinite(x) and x > 0 for x in (o, h, low, c)):
        return False
    slack = h * SLIGHT
    return low <= min(o, c) + slack and h >= max(o, c) - slack


def far_off(t: str, bar: Mapping[str, float], last: float | None) -> str | None:
    """Why this day's prices look wrong beside the last sound close, or None.

    All four are looked at: a false lowest price would set off a protective sale.
    """
    limit = LIMIT_CRYPTO if is_crypto(t) else LIMIT_STOCK
    for name in ("open", "high", "low", "close") if last else ():
        times = bar[name] / last
        if max(times, 1 / times) >= limit * (1 - EPS):
            return f"{name} {bar[name]:.6g} is {times:.3g} times the last sound close, {last:.6g}"
    return None


def pending_steps(season: Season, cal: Calendar) -> list[Step]:
    steps = list(cal.steps())
    return steps[steps.index(season.settled) + 1 :] if season.settled else steps


def settle(
    season: Season,
    cal: Calendar,
    bars: Bars,
    now: datetime,
    splits: Mapping[date, Mapping[str, float]] | None = None,
) -> tuple[Season, list[Event]]:
    """Settle every step complete at `now` that is not settled yet.

    `splits` maps a day to `{ticker: new shares per old share}`, from that day's
    opening. Give every split known, those after the days to settle included: a
    supplier may already have divided the days before one. Running this twice
    settles nothing twice.
    """
    work = _Work(season)
    for step in pending_steps(season, cal):
        if cal.complete_at(step) > now:
            break
        _settle_step(work, cal, bars, step, splits or {})
    return work.result


def settle_for_session(
    season: Season,
    cal: Calendar,
    bars: Bars,
    session: date,
    now: datetime,
    splits: Mapping[date, Mapping[str, float]] | None = None,
) -> tuple[Season, list[Event]]:
    """Settle what a session needs, and no more: up to its day's US close.

    A session retried after midnight UTC must use this and not `settle`. It then
    sees what the evening saw, and does not wait for that day's cryptocurrencies,
    which often arrive after the last retry. When an earlier day is what is
    missing, this raises PricesNotReady: try again later in the night.
    """
    evening = cal.complete_at(Step(session, "stocks"))
    return settle(season, cal, bars, min(now, evening), splits)


def close_before(bars: Bars, t: str, day: date) -> float | None:
    """The supplier's own last close before a name's first day in the season, when
    there is nothing of ours to compare with."""
    before = (bars(t, day - timedelta(days=n)) for n in range(1, 8))
    return next((float(b["close"]) for b in before if sound(b)), None)


def _in_our_unit(
    season: Season, bars: Bars, t: str, day: date, bar: Mapping[str, float],
    ahead: Sequence[float],
) -> Mapping[str, float] | None:
    """`bar` in the unit of `day`, when splits (`ahead`, in order) come after it.

    The supplier may have divided it already. Its own previous bar tells: compared
    with the close saved that day, it shows the unit without being fooled by a real
    move. But the price files can hold both units side by side for a few days, so
    the price itself must then agree. If it does not, None: a person must check.
    The unit stated in a `release` settles that doubt, once.
    """
    ratios = [math.prod(ahead[:n]) for n in range(len(ahead) + 1)]

    def nearest(x: float) -> float:
        return min(ratios, key=lambda r: abs(math.log(x * r)))

    unit, saved = 1.0, season.closes.get(t)
    if saved is None:
        saved = close_before(bars, t, day)
    elif sound(b := bars(t, season.close_day[t])):
        unit = nearest(b["close"] / saved)
    if saved and (seen := nearest(bar["close"] / saved)) != unit:
        stated = season.released.get(t)
        if stated is None:
            return None
        unit = 1.0 if stated == REAL_MOVE else seen if seen != 1 else unit
    return {k: bar[k] * unit for k in ("open", "high", "low", "close")}


def _settle_step(
    work: _Work,
    cal: Calendar,
    bars: Bars,
    step: Step,
    all_splits: Mapping[date, Mapping[str, float]],
) -> None:
    season, day = work.season, step.day
    splits = all_splits.get(day, {})
    today: dict[str, Mapping[str, float]] = {}
    for part in step.covers:
        if part == "stocks" and not cal.trades(day):
            if lost := [t for t in splits if not is_crypto(t)]:
                raise ValueError(f"a split of {lost} on {day}, when the market is closed")
            continue
        names = [t for t in UNIVERSE if is_crypto(t) == (part == "crypto")]
        found = {t: b for t in names if (b := bars(t, day)) is not None}
        trading = [t for t in names if t not in season.frozen]
        absent = [t for t in trading if t not in found]
        if len(absent) > max(1, MOST_ABSENT * len(trading)):
            raise PricesNotReady(f"{part} of {day}: {len(absent)} prices absent, {absent[:3]}...")
        for t in names:
            if t in splits and (t, str(day)) not in season.splits:
                work.emit("split", day=str(day), ticker=t, ratio=splits[t])
            if t in season.frozen:
                continue
            bar, why = found.get(t), "price missing or unsound"
            ahead = [all_splits[d][t] for d in sorted(all_splits) if d > day and t in all_splits[d]]
            if sound(bar) and ahead:
                bar = _in_our_unit(season, bars, t, day, bar, ahead)
                why = "a split is coming and the price may already be divided"
            if sound(bar):
                bar = {k: float(bar[k]) for k in ("open", "high", "low", "close")}
                bar["low"], bar["high"] = min(bar.values()), max(bar.values())
                last = season.closes.get(t) or close_before(bars, t, day)
                why = far_off(t, bar, last)
            if sound(bar) and why is None:
                today[t] = bar
            else:
                work.emit("freeze", day=str(day), ticker=t, why=why)

    for account in season.books:
        desk = _Desk(work, account, step, today, count=day in cal.score_days)
        for part in step.covers:
            desk.opening(part)
        for part in step.covers:
            desk.waiting(part)
        for part in step.covers:
            desk.protect(part)
        if day in cal.sessions and step.part == "stocks":
            desk.expire()

    work.emit(
        "close",
        day=str(day),
        part=step.part,
        closes={t: float(b["close"]) for t, b in today.items()},
    )
    if day in cal.score_days and step.part != "crypto":
        event = _score(season, str(day), cal.week(day))
        work.emit(event.pop("kind"), **event)


class _Desk:
    """One account on one step."""

    def __init__(
        self, work: _Work, account: str, step: Step, today: Mapping, count: bool
    ) -> None:
        self.work, self.account, self.step, self.today = work, account, step, today
        self.count = count  # the week is scored today: nothing can be put on hold

    @property
    def book(self) -> Book:
        return self.work.season.books[self.account]

    def emit(self, kind: str, **fields: Any) -> None:
        self.work.emit(kind, account=self.account, day=str(self.step.day), **fields)

    def of(self, part: str, items: Iterable) -> list:
        return [i for i in items if is_crypto(i.ticker) == (part == "crypto")]

    def refuse(self, order: Order, reason: str) -> None:
        self.emit(
            "refuse", id=order.id, stage="opening", reason=reason, order=_shown(order)
        )

    def sell(self, t: str, price: float, cause: str, id_: str | None = None, **more) -> float:
        shares = more.pop("shares", self.book.positions[t].shares)
        amount = shares * price
        fee = sale_fee(t, amount)
        self.emit(
            "fill", id=id_ or f"{self.step.day}-{self.account}-{t}-{cause}",
            side="SELL", cause=cause, ticker=t, shares=shares, price=price,
            amount=amount, fee=fee, **more,
        )
        return amount - fee

    def buy(self, id_: str, t: str, usd: float, price: float, stop: float | None, cause: str) -> None:
        self.emit(
            "fill", id=id_, side="BUY", cause=cause, ticker=t, shares=usd / price,
            price=price, amount=usd, fee=fee_on(t, usd), stop=stop,
        )

    # -- at the opening --

    def opening(self, part: str) -> None:
        day, book = self.step.day, self.book
        due = [o for o in self.of(part, book.orders) if o.day <= day]
        night = book.night_cash if part == "crypto" else math.inf

        for o in due:
            if o.action == "MOVE_STOP":
                if o.ticker in book.positions:
                    self.emit("stop", id=o.id, ticker=o.ticker, stop=o.stop)
                else:
                    self.refuse(o, "no longer held")
        for o in due:
            if o.action != "SELL":
                continue
            if o.ticker in self.work.season.frozen:
                self.refuse(o, "the name is frozen")
            elif o.ticker not in book.positions:
                self.refuse(o, "no longer held")
            else:
                night += self.sell(o.ticker, self.today[o.ticker]["open"], "order", o.id)
        night += self._gaps(part)
        # A machine's list is all stocks or all cryptocurrencies.
        if is_crypto(LISTS[self.account][0]) == (part == "crypto"):
            for plan in [p for p in book.plans if p.day <= day]:
                self._carry_out(plan)
        for o in due:
            if o.action != "BUY" or o.hold:
                continue
            if o.limit is not None:
                bar = self.today.get(o.ticker)
                if bar and self._active(o) and bar["open"] <= o.limit:
                    self._try_buy(o, bar["open"], night)
                continue
            if o.ticker in self.work.season.frozen:
                self.refuse(o, "the name is frozen")
            elif self._try_buy(o, self.today[o.ticker]["open"], night):
                night -= o.usd + fee_on(o.ticker, o.usd)
        self._gaps(part)
        if part == "crypto":
            self._decide_held(night)

    def _decide_held(self, night: float) -> None:
        """Decide the stock purchases that were waiting to know what midnight did.
        `night` is the cash left once every cryptocurrency order has filled."""
        for o in [o for o in self.book.orders if o.hold]:
            hold = o.hold
            if o.ticker in self.work.season.frozen:
                self.refuse(o, "the name is frozen")
                continue
            if self._fill_or_refuse(o, hold.price, night + hold.since_midnight):
                night -= o.usd + fee_on(o.ticker, o.usd)
            # `protect` left this name alone: filled or not, its turn is now.
            if (p := self.book.positions.get(o.ticker)) and p.stop:
                if hold.at_opening and hold.price < p.stop:
                    self.sell(o.ticker, hold.price, "protective-opening", self._unique(o.ticker))
                elif hold.low <= p.stop:
                    self.sell(o.ticker, p.stop, "protective", self._unique(o.ticker))

    def _gaps(self, part: str) -> float:
        """Sell at the opening whatever opened below its protective price."""
        got = 0.0
        for t, p in list(self.book.positions.items()):
            bar = self.today.get(t)
            if bar and is_crypto(t) == (part == "crypto") and p.stop and bar["open"] < p.stop:
                got += self.sell(t, bar["open"], "protective-opening", self._unique(t))
        return got

    def _unique(self, t: str) -> str:
        """A name can be sold protectively twice in one day: once as held, once
        as bought again at the same opening."""
        stem, n = f"{self.step.day}-{self.account}-{t}-protective", 1
        while f"fill:{stem}-{n}" in self.work.season.ids:
            n += 1
        return f"{stem}-{n}"

    def _active(self, o: Order) -> bool:
        """Is this waiting purchase checked today? The last day is the one of the
        session it expires at, for a stock: the market closes before the session.
        A cryptocurrency's last day is the one before, because `expire` runs
        between the two halves of a session day."""
        return o.day <= self.step.day and (o.expires is None or self.step.day <= o.expires)

    def _try_buy(self, o: Order, price: float, night: float = math.inf) -> bool:
        if is_crypto(o.ticker) or self.step.part != "stocks":
            return self._fill_or_refuse(o, price, min(self.book.cash, night))

        # The stock half of a session day: midnight's cash is not known yet. Wait
        # for it only if it can change the answer, and never on the day of a score.
        claimed, unclaimed, sold, most = self._midnight()
        cost = o.usd + fee_on(o.ticker, o.usd)
        fits = cost <= (self.book.cash - claimed) * (1 + EPS)
        fits = fits and len({*self.book.positions, o.ticker}) <= MAX_HOLDINGS
        unsure = unclaimed or any(x.hold for x in self.book.orders)
        could = cost <= (self.book.cash - claimed + sum(most.values())) * (1 + EPS)
        could = could and len({*self.book.positions, o.ticker} - set(most)) <= MAX_HOLDINGS
        if not self.count and could and (unsure or not fits):
            closes = self.work.season.closes
            cash = self.book.cash - claimed + math.fsum(
                a - sale_fee(t, a) for t in sold for a in [self.book.positions[t].shares * closes[t]]
            ) - math.fsum(
                x.usd + fee_on(x.ticker, x.usd)
                for x in self.book.orders if x.hold and x.hold.likely
            )
            self.emit(
                "hold", id=o.id, ticker=o.ticker, price=price,
                since_midnight=self.book.cash - self.book.night_cash,
                low=self.today[o.ticker]["low"], at_opening=price != o.limit,
                likely=cost <= cash,
            )
            return False
        return self._fill_or_refuse(o, price, self.book.cash - claimed)

    def _fill_or_refuse(self, o: Order, price: float, available: float) -> bool:
        if len({*self.book.positions, o.ticker}) > MAX_HOLDINGS:
            self.refuse(o, "more than five holdings")
        elif o.usd + fee_on(o.ticker, o.usd) > available * (1 + EPS):
            self.refuse(o, "not enough cash when it fills")
        else:
            cause = "order" if o.limit is None else "waiting"
            self.buy(o.id, o.ticker, o.usd, price, o.stop, cause)
            return True
        return False

    def _midnight(self) -> tuple[float, bool, list[str], dict[str, float]]:
        """What today's midnight, not settled yet, may do to the cash: the cost of
        the coins it can certainly pay for, whether it has others to buy, the coins
        ordered sold, and the most that each coin it may sell can bring in."""
        claimed, unclaimed, frozen = 0.0, False, self.work.season.frozen
        due = [
            o for o in self.of("crypto", self.book.orders)
            if o.day <= self.step.day and o.limit is None and o.ticker not in frozen
        ]
        for o in due:
            if o.action == "BUY":
                cost = o.usd + fee_on(o.ticker, o.usd)
                if claimed + cost <= self.book.night_cash * (1 + EPS):
                    claimed += cost
                else:
                    unclaimed = True
        sold = [o.ticker for o in due if o.action == "SELL" and o.ticker in self.book.positions]
        moved = {o.ticker: o.stop for o in due if o.action == "MOVE_STOP"}
        most = {}
        for t, p in self.book.positions.items():
            if t in sold:  # twice its last close: no opening at midnight comes near
                most[t] = 2 * p.shares * self.work.season.closes[t]
            elif is_crypto(t) and p.stop and t not in frozen:
                most[t] = p.shares * max(p.stop, moved.get(t, 0.0))
        return claimed, unclaimed, sold, most

    # -- during the day --

    def waiting(self, part: str) -> None:
        for o in self.of(part, list(self.book.orders)):
            bar = self.today.get(o.ticker)
            if o.action == "BUY" and o.limit and not o.hold and bar and self._active(o):
                if bar["low"] <= o.limit:
                    self._try_buy(o, o.limit)

    def protect(self, part: str) -> None:
        undecided = {o.ticker for o in self.book.orders if o.hold}
        for t, p in list(self.book.positions.items()):
            bar = self.today.get(t) if t not in undecided else None
            if bar and is_crypto(t) == (part == "crypto") and p.stop and bar["low"] <= p.stop:
                self.sell(t, p.stop, "protective", self._unique(t))

    def expire(self) -> None:
        for o in list(self.book.orders):
            if o.expires and o.expires <= self.step.day:
                self.emit("expire", id=o.id, ticker=o.ticker, limit=o.limit)

    # -- machines --

    def _carry_out(self, plan: Plan) -> None:
        """Hold `plan.wanted` in equal parts of 99.5% of the book, at the opening.

        A frozen name is neither bought nor sold: a wanted one not held leaves its
        share in cash, a held one keeps its place in the book.
        """
        book, frozen = self.book, self.work.season.frozen
        wanted = list(plan.wanted)
        if not (plan.only_if_changed and set(wanted) == set(book.positions)):
            opens = {
                t: self.today[t]["open"] if t in self.today else self.work.season.closes[t]
                for t in {*book.positions, *(w for w in wanted if w not in frozen)}
            }
            worth = {t: p.shares * opens[t] for t, p in book.positions.items()}
            invest = MACHINE_INVESTS * (book.cash + sum(worth.values()))
            for t in [t for t in worth if t not in wanted and t not in frozen]:
                self.sell(t, opens[t], "machine", f"{plan.id}-{t}")
            free = [t for t in wanted if t not in frozen]
            stuck = sum(w for t, w in worth.items() if t in frozen)
            if free:
                part = max(0.0, min(invest / len(wanted), (invest - stuck) / len(free)))
                gap = {t: part - worth.get(t, 0.0) for t in free}
                for t in [t for t in free if gap[t] < -CENT]:
                    self.sell(
                        t, opens[t], "machine", f"{plan.id}-{t}",
                        shares=-gap[t] / opens[t], partial=True,
                    )
                for t in [t for t in free if gap[t] > CENT]:
                    usd = min(gap[t], _affordable(t, book.cash))
                    if usd > CENT:
                        self.buy(f"{plan.id}-{t}", t, usd, opens[t], None, "machine")
        left = sorted(t for t in {*wanted, *book.positions} if t in frozen)
        self.emit("plan-done", id=plan.id, frozen=left)


def _affordable(t: str, cash: float) -> float:
    if is_crypto(t):
        return cash / (1 + FEE_CRYPTO)
    return min(cash - FEE_LEAST, cash / (1 + FEE_STOCK))


def _shown(o: Order) -> Event:
    fields = ("action", "ticker", "usd", "stop", "limit", "why")
    return {k: v for k in fields if (v := getattr(o, k)) not in (None, "")}


# --- sessions -----------------------------------------------------------------


def _check_session(season: Season, cal: Calendar, session: date, saved_at: datetime) -> None:
    if saved_at.tzinfo is None:
        raise ValueError("saved_at needs a time zone")
    if session not in cal.sessions:
        raise SessionRefused(f"no session on {session}")
    if saved_at >= cal.deadline(session):
        raise SessionRefused(f"the session of {session} is lost: too late to save it")
    # Nothing later is required: a night retry plays on the evening's state.
    if not season.settled or season.settled.day < session:
        raise SessionRefused(f"{session} is not settled yet")
    if saved_at < cal.complete_at(Step(session, "stocks")):
        raise SessionRefused(f"the session of {session} has not started")


def submit(
    season: Season,
    cal: Calendar,
    account: str,
    session: date,
    saved_at: datetime,
    answer: Any,
    absent: str = "no answer",
) -> tuple[Season, list[Event]]:
    """Save one character's session: its orders, each kept or refused.

    `answer` is `{"orders": [...]}` as the character wrote it, or None when it sits
    out, with the reason in `absent`. A refused order is recorded as given (see
    `_as_given`) and dropped. It is never corrected and never asked for again.
    """
    _check_session(season, cal, session, saved_at)
    if account not in CHARACTERS:
        raise ValueError(f"{account} is not a character")
    if season.books[account].session == session:
        raise SessionRefused(f"{account} already played the session of {session}")
    work = _Work(season)
    head = dict(account=account, day=str(session), saved_at=saved_at.isoformat())
    if answer is None:
        work.emit("session", **head, status="absent", why=absent)
        return work.result
    work.emit("session", **head, status="played")

    raw = answer.get("orders") if isinstance(answer, Mapping) else None
    if not isinstance(raw, list):
        work.emit(
            "refuse", account=account, day=str(session), id=f"{session}-{account}-0",
            stage="saving", reason="the answer is not a list of orders", order=_as_given(answer),
        )
        return work.result
    numbered = list(enumerate(raw, 1))
    # Sales first: they free a place and cash for the purchases beside them.
    numbered.sort(key=lambda p: not (isinstance(p[1], Mapping) and p[1].get("action") == "SELL"))
    for n, o in numbered:
        id_ = f"{session}-{account}-{n}"
        order, reason = _judge(work.season, cal, account, session, saved_at, id_, o)
        if reason:
            work.emit(
                "refuse", account=account, day=str(session), id=id_, stage="saving",
                reason=reason, order=_as_given(o),
            )
        else:
            fields = {k: v for k, v in vars(order).items() if v is not None}
            fields = {k: str(v) if isinstance(v, date) else v for k, v in fields.items()}
            work.emit("order", account=account, **fields)
    return work.result


def _number(x: Any) -> float | None:
    """A finite number above zero, or None. Numbers written as text are accepted."""
    if isinstance(x, bool):
        return None
    try:
        x = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def _as_given(o: Any) -> Any:
    """What the character wrote, unchanged. As text only when JSON cannot hold it
    (an infinite number) or when it is too long, and then cut."""
    try:
        text = json.dumps(o, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        try:
            return json.dumps(o)[:LONGEST_ORDER]
        except (TypeError, ValueError, RecursionError):
            return f"unreadable {type(o).__name__}"
    return json.loads(text) if len(text) <= LONGEST_ORDER else text[:LONGEST_ORDER]


def _absurd(stop: float, reference: float) -> bool:
    return not (
        STOP_FARTHEST * reference * (1 - EPS) <= stop <= STOP_NEAREST * reference * (1 + EPS)
    )


def _judge(
    season: Season, cal: Calendar, account: str, session: date, saved_at: datetime,
    id_: str, o: Any,
) -> tuple[Order | None, str | None]:
    book = season.books[account]
    if session == cal.end:
        return None, "the last session takes no new orders"
    if not isinstance(o, Mapping) or o.get("action") not in ("BUY", "SELL", "MOVE_STOP"):
        return None, "not an order"
    action, t = o["action"], o.get("ticker")
    if not isinstance(t, str) or t not in LISTS[account]:
        return None, "not on the list"
    # Released but never priced yet: there is no last close to measure against.
    if t not in season.closes or (t in season.frozen and action != "MOVE_STOP"):
        return None, "the name is frozen"
    day = cal.fill_day(t, saved_at)
    part = "crypto" if is_crypto(t) else "stocks"
    if not any(s.day == day and part in s.covers for s in cal.steps()):
        return None, "the season ends before it could fill"
    if not any(s.day == day and part in s.covers for s in pending_steps(season, cal)):
        raise SessionRefused(f"{day} is already settled: an order cannot fill in the past")
    selling = {x.ticker for x in book.orders if x.action == "SELL"}
    kept = {h: p for h, p in book.positions.items() if h not in selling}
    why = str(o.get("why") or "")

    if action == "SELL":
        if t not in kept:
            return None, "not held"
        return Order(id_, action, t, day, why=why), None

    if action == "MOVE_STOP":
        if t not in kept:
            return None, "not held"
        stop = _number(o.get("new_stop") or o.get("stop"))
        if stop is None:
            return None, "no protective price"
        if _absurd(stop, season.closes[t]):
            return None, "absurd protective price"
        return Order(id_, action, t, day, stop=stop, why=why), None

    usd, stop, limit = _number(o.get("usd")), _number(o.get("stop")), None
    if usd is None:
        return None, "no amount"
    if o.get("limit") is not None:
        limit = _number(o["limit"])
        if limit is None:
            return None, "the waiting price is not a price"
        if limit >= season.closes[t]:
            return None, "the waiting price is not below the last close"
    if stop is None:
        return None, "no protective price"
    if _absurd(stop, limit or season.closes[t]):
        return None, "absurd protective price"
    buys = [x for x in book.orders if x.action == "BUY" and (not x.hold or x.hold.likely)]
    if limit and any(x.limit and not x.hold and x.ticker == t for x in buys):
        return None, "already one waiting purchase on this name"
    if len({*kept, *(x.ticker for x in buys), t}) > MAX_HOLDINGS:
        return None, "more than five holdings"
    held = kept[t].shares * season.closes[t] if t in kept else 0.0
    planned = held + sum(x.usd for x in buys if x.ticker == t) + usd
    if planned > MAX_WEIGHT * value(book, season.closes) * (1 + EPS):
        return None, "more than 40% of the book in one name"
    expires = cal.next_session(session) if limit else None
    return Order(id_, action, t, day, usd, stop, limit, expires, why), None


# --- machines -----------------------------------------------------------------


def momentum_3(history: Mapping[str, Sequence[float]]) -> list[str]:
    """The three biggest risers over the last 21 trading days; ties keep list order."""
    names = LISTS["momentum-3"]
    if short := [t for t in names if len(history[t]) <= MOMENTUM_DAYS]:
        raise ValueError(f"fewer than {MOMENTUM_DAYS + 1} closes for {short}")
    rise = {t: history[t][-1] / history[t][-1 - MOMENTUM_DAYS] for t in names}
    return sorted(names, key=lambda t: -rise[t])[:MOMENTUM_NAMES]


def the_200(closes: Sequence[float]) -> list[str]:
    if len(closes) < AVERAGE_DAYS:
        raise ValueError(f"fewer than {AVERAGE_DAYS} closes for bitcoin")
    average = math.fsum(closes[-AVERAGE_DAYS:]) / AVERAGE_DAYS
    return ["BTC-USD"] if closes[-1] > average else []


def the_coin(week: int, seed: str = COIN_SEED) -> list[str]:
    return random.Random(seed.format(week=week)).sample(list(LISTS["the-coin"]), COIN_NAMES)


def run_machines(
    season: Season,
    cal: Calendar,
    session: date,
    saved_at: datetime,
    history: Callable[[str, date], Sequence[float]],
    coin_seed: str = COIN_SEED,
) -> tuple[Season, list[Event]]:
    """Save the machines' choices. `history(ticker, day)` gives closes up to `day`.

    Weekly machines choose at the first session of the week that is held and is
    not a Monday holiday. The choice is saved, so it is never worked out again. A
    machine whose price history cannot be read sits out, on record, keeps what it
    holds and tries again at the next session; it never picks from what is left.
    """
    _check_session(season, cal, session, saved_at)
    work = _Work(season)
    if session == cal.end or cal.machines_rest(session):
        return work.result
    week = cal.week(session)

    def closes(t: str) -> Sequence[float]:
        # A name frozen since the first day has no sound close of its own yet.
        return history(t, season.close_day.get(t, cal.eve))

    def choose(machine: str) -> list[str]:
        if machine == "momentum-3":
            return momentum_3({t: closes(t) for t in LISTS[machine]})
        if machine == "the-200":
            return the_200(closes("BTC-USD"))
        if machine == "the-coin":
            return the_coin(week, coin_seed)
        return list(LISTS[machine])

    for machine in MACHINES:
        book = work.season.books[machine]
        if book.session == session:
            continue
        if machine != "the-200" and book.acted_week == week:
            continue
        if machine == "buy-and-forget" and book.acted_week:
            continue
        head = dict(account=machine, day=str(session), saved_at=saved_at.isoformat())
        try:
            wanted = choose(machine)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the others
            why = f"its prices could not be read: {exc or type(exc).__name__}"
            work.emit("session", **head, status="absent", why=why)
            continue
        work.emit("session", **head, status="played")
        work.emit(
            "plan", account=machine, id=f"{session}-{machine}", week=week,
            day=str(cal.fill_day(wanted[0] if wanted else LISTS[machine][0], saved_at)),
            wanted=wanted, only_if_changed=machine == "the-200",
        )
    return work.result


# --- score --------------------------------------------------------------------


def _duel(a: str, b: str, *tables: Mapping[str, float]) -> str | None:
    """The better of two on the first table where they differ, or None: a draw."""
    for table in tables:
        if table[a] != table[b]:
            return a if table[a] > table[b] else b
    return None


def forfeit_place(place: str, week: int, tied: list[str], holder: str | None) -> str:
    """Who is "first" or "last" when `tied` are level on the week and the season.

    Whoever held the place the week before keeps it. Otherwise a draw anyone can
    check, among the tied names in the printed order.
    """
    if len(tied) == 1:
        return tied[0]
    if holder in tied:
        return holder
    return random.Random(FORFEIT_SEED.format(week=week, place=place)).choice(tied)


def _score(season: Season, day: str, week: int) -> Event:
    values = {a: value(b, season.closes) for a, b in season.books.items()}
    weekly = {a: percent(v, season.books[a].counted) for a, v in values.items()}
    total = {a: percent(v, season.capital) for a, v in values.items()}
    rank = {c: (weekly[c], total[c]) for c in CHARACTERS}
    best, worst = max(rank.values()), min(rank.values())
    first = [c for c in CHARACTERS if rank[c] == best]
    last = [c for c in CHARACTERS if rank[c] == worst]
    held = season.scores[-1]["forfeit"] if season.scores else {}
    writer = forfeit_place("first", week, first, held.get("first"))
    # When all seven are level, nobody may rewrite their own bio.
    losers = [c for c in last if c != writer]
    return {
        "kind": "score",
        "day": day,
        "week": week,
        "values": values,
        "week_score": weekly,
        "season_score": total,
        "duels": {c: _duel(c, m, weekly, total) for c, m in DUELS.items()},
        "ranking": sorted(CHARACTERS, key=lambda c: -total[c]),
        # Everyone level at each end, then the one name the forfeit goes by.
        "first": first,
        "last": last,
        "forfeit": {
            "first": writer,
            "last": forfeit_place("last", week, losers, held.get("last")),
        },
    }


def final_duels(season: Season) -> dict[str, str | None]:
    """Who won each duel at the end: the season score alone; level is a draw."""
    total = season.scores[-1]["season_score"]
    return {c: _duel(c, m, total) for c, m in DUELS.items()}

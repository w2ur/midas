"""Whatever is ordered and whatever prices do, the books balance.

The totals here are added up from the saved events by this file's own sums, not
by the engine's functions.
"""

import math
from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.v2.helpers import evening
from v2.duel import cast
from v2.duel.calendar import SEASON_2
from v2.duel.engine import open_season, run_machines, settle, settle_for_session, submit
from v2.duel.ledger import dump, parse, replay

NAMES = ("NVDA", "KO", "GLD", "AAPL", "MU", "BTC-USD", "ETH-USD")
DAYS = [SEASON_2.eve + timedelta(days=n) for n in range(15)]  # two weeks
SESSIONS = [s for s in SEASON_2.sessions if s <= DAYS[-1]]
LATE = timedelta(hours=5)  # 02:50 the next morning

# Wide, but short of what freezes a stock (0.714 and 1.4): a name frozen on the second
# day would leave little to add up. Freezes still come from absent prices.
moves = st.floats(0.72, 1.39, allow_nan=False, allow_infinity=False)
# The whole range too, freezes included.
wild = st.floats(0.6, 1.5, allow_nan=False, allow_infinity=False)
bar = st.none() | st.tuples(moves, moves, moves, moves) | st.tuples(wild, wild, wild, wild)
order = st.fixed_dictionaries(
    dict(
        action=st.sampled_from(["BUY", "BUY", "BUY", "SELL", "MOVE_STOP"]),
        ticker=st.sampled_from(NAMES),
        usd=st.floats(0.01, 4500, allow_nan=False),
        stop=st.floats(0.65, 1.0, allow_nan=False),
        limit=st.none() | st.floats(0.8, 1.02, allow_nan=False),
    )
)
story = st.fixed_dictionaries(
    dict(
        bars=st.dictionaries(
            st.tuples(st.sampled_from(NAMES), st.sampled_from(DAYS)), bar, max_size=40
        ),
        orders=st.dictionaries(
            st.tuples(st.sampled_from(["yolo", "frenchie", "pincher"]), st.sampled_from(SESSIONS)),
            st.lists(order, max_size=6),
            max_size=12,
        ),
        late=st.sets(st.sampled_from(SESSIONS)),
    )
)


def play(plot):
    level: dict[tuple[str, date], dict | None] = {}
    for name in NAMES:
        last = 100.0
        for d in DAYS:
            given_bar = plot["bars"].get((name, d), (1.0, 1.0, 1.0, 1.0))
            # One absent cryptocurrency freezes it; two mean the day has not arrived.
            if given_bar is None and name != "ETH-USD":
                level[name, d] = None
                continue
            o, h, low, c = (last * m for m in given_bar or (1.0,) * 4)
            level[name, d] = dict(open=o, high=max(o, h, c), low=min(o, low, c), close=c)
            last = c

    def bars(t, d):
        if t in NAMES:
            return level.get((t, d), dict.fromkeys(("open", "high", "low", "close"), 100.0))
        return dict(open=100.0, high=100.0, low=100.0, close=100.0)

    def history(t, d):
        base = [100.0 + (hash_of(t, d) % 7) * k / 200 for k in range(200)]
        return base

    season, events = open_season(SEASON_2)
    for s in SESSIONS:
        at = evening(s) + (LATE if s in plot["late"] else timedelta())
        season, new = settle_for_session(season, SEASON_2, bars, s, at)
        events += new
        for account in ("yolo", "frenchie", "pincher"):
            wanted = []
            for o in plot["orders"].get((account, s), []):
                last = season.closes.get(o["ticker"], 100.0)
                limit = o["limit"] and o["limit"] * last
                wanted.append({**o, "limit": limit, "stop": o["stop"] * (limit or last)})
            season, new = submit(season, SEASON_2, account, s, at, {"orders": wanted})
            events += new
        season, new = run_machines(season, SEASON_2, s, at, history)
        events += new
    season, new = settle(season, SEASON_2, bars, datetime(2027, 2, 15, tzinfo=UTC))
    return season, events + new


def hash_of(t, d):
    return sum(map(ord, t)) + d.toordinal()  # not hash(): that changes at each run


@given(story)
def test_the_books_balance(plot):
    season, events = play(plot)

    for account, book in season.books.items():
        fills = [e for e in events if e["kind"] == "fill" and e["account"] == account]
        bought = math.fsum(e["amount"] for e in fills if e["side"] == "BUY")
        sold = math.fsum(e["amount"] for e in fills if e["side"] == "SELL")
        fees = math.fsum(e["fee"] for e in fills)
        # Cash is what is left of the 10,000 after purchases, sales and fees.
        assert book.cash == pytest.approx(10_000 - bought + sold - fees, abs=1e-6)
        assert book.cash >= 0
        # Each holding is what was bought minus what was sold.
        for t in {e["ticker"] for e in fills}:
            net = math.fsum(e["shares"] * (1 if e["side"] == "BUY" else -1) for e in fills if e["ticker"] == t)
            held = book.positions[t].shares if t in book.positions else 0.0
            assert held == pytest.approx(net, abs=1e-6)
        # The book is the 10,000, plus what each trade gained since, minus the fees.
        gains = math.fsum(
            e["shares"] * (season.closes[e["ticker"]] - e["price"]) * (1 if e["side"] == "BUY" else -1)
            for e in fills
        )
        worth = book.cash + math.fsum(p.shares * season.closes[t] for t, p in book.positions.items())
        assert worth == pytest.approx(10_000 + gains - fees, abs=1e-6)
        if account in cast.CHARACTERS:
            assert len(book.positions) <= 5
            assert all(p.stop for p in book.positions.values())


@given(story)
def test_the_saved_events_alone_rebuild_the_season(plot):
    season, events = play(plot)
    assert replay(parse(dump(events))) == season
    ids = [e["id"] for e in events if e["kind"] == "fill"]
    assert len(ids) == len(set(ids))

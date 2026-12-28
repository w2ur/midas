"""The rules of `v2/RULES.md`, on prices simple enough to work out by hand.

Unless a test says otherwise, everything costs 100 dollars every day. The sums in
the comments were done from the rules, not read from the engine.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.v2.helpers import World, buy, day, evening, move, sell
from v2.duel import cast
from v2.duel.calendar import SEASON_2
from v2.duel.engine import (
    PricesNotReady,
    SessionRefused,
    final_duels,
    freeze,
    momentum_3,
    release,
    run_machines,
    settle,
    submit,
    the_200,
    the_coin,
)
from v2.duel.ledger import dump, parse, replay

RULES = (Path(__file__).parents[2] / "v2" / "RULES.md").read_text("utf-8")
near = pytest.approx


@pytest.fixture
def world():
    return World()


# --- the rules file and the code say the same thing ---------------------------


def test_the_lists_are_the_printed_ones_in_the_printed_order():
    printed = {}
    for title, body in re.findall(r"^\*\*(.+?)\*\* \(\d+.*?\): (.+)$", RULES, re.M):
        printed[title] = re.findall(r"\(`([^`]+)`\)", body)
    for character, machine in cast.DUELS.items():
        title = f"{cast.CHARACTERS[character]} and {cast.MACHINES[machine]}"
        assert list(cast.LISTS[character]) == list(cast.LISTS[machine]) == printed[title]
    assert len(cast.UNIVERSE) == 69 == len(set(cast.UNIVERSE))


def test_the_calendar_is_the_printed_one():
    assert len(SEASON_2.sessions) == 30 and len(SEASON_2.score_days) == 10
    assert (SEASON_2.start, SEASON_2.end) == (day("02-01"), day("04-09"))
    assert all(d.weekday() == 4 for d in SEASON_2.score_days)
    assert SEASON_2.closures == {day("02-15"), day("03-26")}


# --- rule 1: when an order fills, and the fees --------------------------------


def test_a_stock_fills_at_the_next_opening_and_pays_five_hundredths_of_a_percent(world):
    world.price("NVDA", "02-02", open=102, close=103)
    world.level("NVDA", "02-03", 110)
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    assert world.fills("yolo") == []  # nothing before the opening
    world.evening("02-05")
    # 4000 / 102 = 39.215686 shares; fee 4000 x 0.05% = 2; cash 10000 - 4002 = 5998.
    # Friday: 5998 + 39.215686 x 110 = 5998 + 4313.725490 = 10311.725490: +3.12%.
    assert world.fills("yolo") == [("02-02", "BUY", "NVDA", 102, "order")]
    assert world.book("yolo").cash == near(5998)
    assert world.worth("yolo") == near(10311.725490196)
    assert world.season.scores[0]["week_score"]["yolo"] == 3.12


def test_the_smallest_stock_fee_is_one_dollar_and_a_cryptocurrency_pays_0_4_percent(world):
    world.play("frenchie", "02-01", buy("KO", 500, 90), buy("ETH-USD", 500, 90))
    world.evening("02-03")
    # KO: 500 x 0.05% = 0.25, so 1. ETH: 500 x 0.4% = 2. Cash 10000 - 501 - 502.
    assert world.book("frenchie").cash == near(8997)


def test_a_cryptocurrency_fills_at_the_next_midnight_even_at_the_weekend(world):
    world.price("BTC-USD", "02-06", open=101)
    world.play("satoshi", "02-05", buy("BTC-USD", 1000, 90))
    world.midnight("02-06")
    assert world.fills("satoshi") == [("02-06", "BUY", "BTC-USD", 101, "order")]


def test_a_session_saved_after_midnight_waits_for_the_following_one_for_crypto(world):
    late = datetime(2027, 2, 2, 3, tzinfo=UTC)
    world.play("frenchie", "02-01", buy("BTC-USD", 1000, 90), buy("KO", 1000, 90), at=late)
    world.midnight("02-04")
    assert world.fills("frenchie") == [
        ("02-02", "BUY", "KO", 100, "order"),
        ("02-03", "BUY", "BTC-USD", 100, "order"),
    ]


def test_a_session_is_lost_at_13_30_the_next_day(world):
    limit = datetime(2027, 2, 2, 13, 30, tzinfo=UTC)
    world.until(limit)
    with pytest.raises(SessionRefused, match="lost"):
        submit(world.season, world.cal, "yolo", day("02-01"), limit, {"orders": []})
    world.play("yolo", "02-01", at=limit - timedelta(minutes=1))


def test_a_character_plays_a_session_once_and_only_on_settled_prices(world):
    with pytest.raises(SessionRefused, match="not settled"):
        submit(world.season, world.cal, "yolo", day("02-01"), evening(day("02-01")), None)
    world.play("yolo", "02-01")
    with pytest.raises(SessionRefused, match="already played"):
        world.play("yolo", "02-01")


# --- holidays -----------------------------------------------------------------


def test_presidents_day_orders_of_friday_and_monday_both_fill_on_tuesday(world):
    world.price("NVDA", "02-16", open=104)
    world.play("yolo", "02-12", buy("NVDA", 1000, 90))
    world.play("yolo", "02-15", buy("AMD", 1000, 90))
    world.evening("02-17")
    assert world.fills("yolo") == [
        ("02-16", "BUY", "NVDA", 104, "order"),
        ("02-16", "BUY", "AMD", 100, "order"),
    ]


def test_a_stock_waited_for_on_the_friday_before_a_holiday_expires_unchecked(world):
    world.price("NVDA", "02-16", open=100, low=80)
    world.play("yolo", "02-12", buy("NVDA", 1000, 90, limit=95))
    world.evening("02-17")
    assert world.fills("yolo") == []
    assert [e["day"] for e in world.events if e["kind"] == "expire"] == ["2027-02-15"]


def test_good_friday_s_week_is_scored_on_thursday_s_close(world):
    world.level("NVDA", "03-25", 105)  # Thursday
    world.level("NVDA", "03-29", 200)  # Monday: too late for that week
    world.level("BTC-USD", "03-25", 110)  # Thursday, its last complete day
    world.level("BTC-USD", "03-26", 300)  # Friday, not complete at the session
    world.play("frenchie", "03-22", buy("NVDA", 2000, 80), buy("BTC-USD", 2000, 80))
    world.evening("03-26")
    # 20 shares and 20 coins. Fees 1 and 8. Cash 10000 - 4000 - 9 = 5991.
    # 5991 + 20 x 105 + 20 x 110 = 10291: +2.91%.
    score = world.season.scores[-1]
    assert (score["week"], score["day"]) == (8, "2027-03-26")
    assert score["values"]["frenchie"] == near(10291)
    assert score["week_score"]["frenchie"] == 2.91
    # An order of Good Friday evening fills on Monday.
    world.play("frenchie", "03-26", sell("NVDA"))
    world.evening("03-29")
    assert world.fills("frenchie")[-1] == ("03-29", "SELL", "NVDA", 200, "order")


# --- rules 2 and 3: the protective sale ---------------------------------------


def test_the_protective_sale_happens_at_its_price_when_the_low_reaches_it(world):
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.price("NVDA", "02-04", open=95, low=90, close=99)
    world.evening("02-05")
    # 40 shares x 90 = 3600, fee 1.80. Cash 10000 - 4002 + 3598.20 = 9596.20.
    assert world.fills("yolo")[-1] == ("02-04", "SELL", "NVDA", 90, "protective")
    assert world.worth("yolo") == near(9596.20)


def test_an_opening_below_the_protective_price_sells_at_the_opening(world):
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.price("NVDA", "02-04", open=85, low=80, high=99, close=99)
    world.evening("02-05")
    # 40 shares x 85 = 3400, fee 1.70. Cash 5998 + 3398.30 = 9396.30: -6.04%.
    assert world.fills("yolo")[-1] == ("02-04", "SELL", "NVDA", 85, "protective-opening")
    assert world.worth("yolo") == near(9396.30)
    assert world.season.scores[0]["week_score"]["yolo"] == -6.04


def test_a_purchase_that_opens_below_its_own_protection_is_sold_at_once(world):
    world.price("NVDA", "02-02", open=88, low=70, high=120, close=120)
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.evening("02-03")
    # Bought and sold at 88, two fees of 2 dollars and nothing else.
    assert world.fills("yolo") == [
        ("02-02", "BUY", "NVDA", 88, "order"),
        ("02-02", "SELL", "NVDA", 88, "protective-opening"),
    ]
    assert world.book("yolo").cash == near(9996)


def test_protective_sales_of_cryptocurrencies_run_on_every_complete_day(world):
    world.play("satoshi", "02-01", buy("BTC-USD", 1000, 90))
    world.price("BTC-USD", "02-03", open=100, low=89)  # a session day
    world.evening("02-03")
    assert len(world.fills("satoshi")) == 1  # that day is not complete yet
    world.midnight("02-03")
    assert world.fills("satoshi")[-1] == ("02-03", "SELL", "BTC-USD", 90, "protective")


def test_a_moved_protection_never_applies_to_prices_from_before_the_move(world):
    """Wednesday evening raises it to 97; bitcoin had already been to 95 that day."""
    world.play("satoshi", "02-01", buy("BTC-USD", 1000, 80))
    world.price("BTC-USD", "02-03", open=100, low=95)
    world.play("satoshi", "02-03", move("BTC-USD", 97))
    world.midnight("02-03")
    assert len(world.fills("satoshi")) == 1
    world.price("BTC-USD", "02-04", open=100, low=96)
    world.midnight("02-04")
    assert world.fills("satoshi")[-1] == ("02-04", "SELL", "BTC-USD", 97, "protective")


def test_buying_more_sets_one_protection_for_the_whole_holding(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    world.play("yolo", "02-03", buy("NVDA", 1000, 80))
    world.price("NVDA", "02-05", open=100, low=85)
    world.evening("02-05")
    held = world.book("yolo").positions["NVDA"]
    assert (held.shares, held.stop) == (near(20), 80)


# --- rules 4, 5 and 7: waiting purchases --------------------------------------


@pytest.mark.parametrize(
    ("opening", "low", "price"), [(97, 94, 95), (97, 95, 95), (93, 92, 93), (97, 95.01, None)]
)
def test_a_waiting_purchase_fills_at_its_price_or_at_a_lower_opening(world, opening, low, price):
    world.price("NVDA", "02-03", open=opening, low=low)
    world.play("yolo", "02-01", buy("NVDA", 1000, 90, limit=95))
    world.evening("02-05")
    fills = [("02-03", "BUY", "NVDA", price, "waiting")] if price else []
    assert world.fills("yolo") == fills


def test_a_waiting_purchase_expires_at_the_next_session(world):
    world.price("NVDA", "02-04", open=97, low=91)
    world.play("yolo", "02-01", buy("NVDA", 1000, 90, limit=95))
    world.evening("02-05")
    assert world.fills("yolo") == [] and world.book("yolo").orders == []


def test_one_day_reaching_both_prices_buys_first_and_sells_second(world):
    world.price("NVDA", "02-02", open=100, low=89, close=100)
    world.play("yolo", "02-01", buy("NVDA", 4000, 90, limit=95))
    world.evening("02-03")
    # 4000 / 95 = 42.105263 shares, sold at 90 for 3789.473684, fee 1.894737.
    # Cash 10000 - 4002 + 3787.578947 = 9785.578947.
    assert world.fills("yolo") == [
        ("02-02", "BUY", "NVDA", 95, "waiting"),
        ("02-02", "SELL", "NVDA", 90, "protective"),
    ]
    assert world.book("yolo").cash == near(9785.578947368)


@pytest.mark.parametrize(
    ("session", "reached", "filled"),
    [
        ("02-01", "02-02", True),  # Tuesday
        ("02-01", "02-03", False),  # Wednesday is a session day, not complete
        ("02-03", "02-04", True),  # Thursday
        ("02-03", "02-05", False),
        ("02-05", "02-06", True),  # Saturday
        ("02-05", "02-07", True),  # Sunday
        ("02-05", "02-08", False),
    ],
)
def test_a_waiting_cryptocurrency_is_checked_on_the_complete_days_between(
    world, session, reached, filled
):
    world.price("BTC-USD", reached, open=100, low=94)
    world.play("satoshi", session, buy("BTC-USD", 2000, 90, limit=95))
    world.midnight("02-10")
    # 2000 at 95, fee 0.4% = 8.
    assert world.fills("satoshi") == (
        [(reached, "BUY", "BTC-USD", 95, "waiting")] if filled else []
    )
    assert world.book("satoshi").cash == near(7992 if filled else 10000)


def test_a_weekend_crash_through_both_prices(world):
    world.price("ETH-USD", "02-06", open=100, low=94, close=94)
    world.price("ETH-USD", "02-07", open=88, low=80, close=85)
    world.play("satoshi", "02-05", buy("ETH-USD", 1900, 90, limit=95))
    world.midnight("02-07")
    # Saturday: 20 coins at 95, fee 7.60. Sunday opens at 88, below 90: 1760, fee 7.04.
    # Cash 10000 - 1907.60 + 1752.96 = 9845.36.
    assert world.fills("satoshi") == [
        ("02-06", "BUY", "ETH-USD", 95, "waiting"),
        ("02-07", "SELL", "ETH-USD", 88, "protective-opening"),
    ]
    assert world.book("satoshi").cash == near(9845.36)


# --- rule 6: sales ------------------------------------------------------------


def test_a_sale_closes_the_holding_and_pays_for_the_purchase_beside_it(world):
    names = ("NVDA", "AMD")
    world.play("yolo", "02-01", *(buy(t, 4000, 80) for t in names), buy("TSLA", 1900, 80))
    # Listed after the purchase on purpose: sales fill first all the same.
    world.play("yolo", "02-03", buy("MU", 3000, 80), sell("NVDA"))
    world.evening("02-05")
    # Cash 10000 - 4002 - 4002 - 1901 = 95; + 4000 - 2 = 4093; - 3000 - 1.50 = 1091.50.
    assert world.refusals("yolo") == []
    assert [f[1:3] for f in world.fills("yolo")[3:]] == [("SELL", "NVDA"), ("BUY", "MU")]
    assert world.book("yolo").cash == near(1091.50)


# --- refusals -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("order", "reason"),
    [
        (buy("AAPL", 1000, 90), "not on the list"),
        (buy("ZZZZ", 1000, 90), "not on the list"),
        (buy("NVDA", 4000.01, 90), "more than 40% of the book in one name"),
        (sell("NVDA"), "not held"),
        (move("NVDA", 90), "not held"),
        (buy("NVDA", 1000, None), "no protective price"),
        (buy("NVDA", 1000, 98.01), "absurd protective price"),
        (buy("NVDA", 1000, 69.99), "absurd protective price"),
        (buy("NVDA", 1000, 93.2, limit=95), "absurd protective price"),
        (buy("NVDA", 1000, 90, limit=100), "the waiting price is not below the last close"),
        (buy("NVDA", 0, 90), "no amount"),
        (buy("NVDA", float("nan"), 90), "no amount"),
        (dict(action="SHORT", ticker="NVDA"), "not an order"),
        ("buy everything", "not an order"),
    ],
)
def test_a_bad_order_is_dropped_with_its_reason_and_the_rest_stand(world, order, reason):
    world.play("yolo", "02-01", order, buy("AMD", 1000, 90))
    assert world.refusals("yolo") == [reason]
    world.evening("02-03")
    assert [f[2] for f in world.fills("yolo")] == ["AMD"]
    json.loads(dump(world.events).splitlines()[-1])  # and it can be saved


@pytest.mark.parametrize("stop", [98, 70])
def test_the_limits_of_the_protective_price_are_allowed(world, stop):
    world.play("yolo", "02-01", buy("NVDA", 4000, stop))
    assert world.refusals("yolo") == []


def test_an_absurd_order_is_recorded_as_given_never_corrected(world):
    world.level("NEM", "02-01", 107)
    world.play("pincher", "02-01", dict(action="BUY", ticker="NEM", usd=900, stop=106.52, why="cheap"))
    refused = next(e for e in world.events if e["kind"] == "refuse")
    assert refused["reason"] == "absurd protective price"
    assert refused["order"] == dict(action="BUY", ticker="NEM", usd=900, stop=106.52, why="cheap")
    world.evening("02-05")
    assert world.fills("pincher") == []


def test_five_holdings_counting_the_waiting_ones(world):
    names = cast.LISTS["yolo"]
    orders = [buy(t, 500, 90, limit=95 if i % 2 else None) for i, t in enumerate(names[:6])]
    world.play("yolo", "02-01", *orders)
    assert world.refusals("yolo") == ["more than five holdings"]
    world.evening("02-03")  # three bought, two waited for and expired
    assert len(world.book("yolo").positions) == 3
    world.play("yolo", "02-03", *(buy(t, 500, 90) for t in names[6:10]), sell(names[0]))
    assert world.refusals("yolo")[1:] == ["more than five holdings"]


def test_one_waiting_purchase_per_name(world):
    world.play("yolo", "02-01", buy("NVDA", 500, 85, 95), buy("NVDA", 500, 85, 92))
    assert world.refusals("yolo") == ["already one waiting purchase on this name"]


def test_forty_percent_counts_what_is_held_and_ordered_and_never_cuts(world):
    world.play("yolo", "02-01", buy("NVDA", 2000, 90), buy("NVDA", 2000, 90), buy("NVDA", 1, 90))
    assert world.refusals("yolo") == ["more than 40% of the book in one name"]
    world.level("NVDA", "02-03", 300)
    world.evening("02-05")
    assert world.book("yolo").positions["NVDA"].shares == near(40)


def test_a_purchase_dearer_than_the_cash_is_refused_whole_when_it_fills(world):
    names = ("NVDA", "AMD", "TSLA")
    world.play("yolo", "02-01", *(buy(t, 3333, 90) for t in names), buy("MU", 1, 90))
    world.evening("02-03")
    # Three times 3333 + 1.6665 is 10003.9995: the third does not fit, the fourth does.
    assert world.refusals("yolo") == ["not enough cash when it fills"]
    assert [f[2] for f in world.fills("yolo")] == ["NVDA", "AMD", "MU"]
    assert world.book("yolo").cash == near(10000 - 2 * 3334.6665 - 2)


def test_a_sale_overtaken_by_the_protective_sale_is_refused_not_repeated(world):
    world.play("satoshi", "02-01", buy("BTC-USD", 1000, 90))
    world.price("BTC-USD", "02-03", open=100, low=85)
    world.play("satoshi", "02-03", sell("BTC-USD"))
    world.midnight("02-04")
    assert world.refusals("satoshi") == ["no longer held"]
    assert len(world.fills("satoshi")) == 2


def test_the_last_session_takes_no_orders_and_sells_nothing(world):
    world.play("yolo", "04-07", buy("NVDA", 1000, 90))
    world.level("NVDA", "04-09", 150)
    world.play("yolo", "04-09", sell("NVDA"))
    assert world.refusals("yolo") == ["the last session takes no new orders"]
    # 10 shares at 150, cash 10000 - 1001 = 8999: 10499.
    assert world.season.scores[-1]["season_score"]["yolo"] == 4.99
    assert len(world.season.scores) == 10
    world.midnight("04-12")
    assert world.season.settled.key == "2027-04-09 stocks"


# --- the two troublemakers: stocks and cryptocurrencies from one purse ---------


def test_a_coin_at_midnight_cannot_be_paid_by_a_stock_sold_in_the_afternoon(world):
    world.play(
        "pincher", "02-01", buy("NVDA", 4000, 80), buy("KO", 4000, 80), buy("GLD", 1500, 80)
    )
    world.play("pincher", "02-03", sell("NVDA"), buy("BTC-USD", 2000, 80), buy("AAPL", 2000, 80))
    world.evening("02-05")
    assert world.refusals("pincher") == ["not enough cash when it fills"]
    assert "AAPL" in world.book("pincher").positions


def test_a_coin_bought_at_midnight_keeps_its_cash_from_that_day_s_stocks(world):
    """A late Monday puts the coin's midnight on Wednesday, a session day whose
    stocks settle first. The waiting stock must not take the coin's money."""
    late = datetime(2027, 2, 2, 3, tzinfo=UTC)
    world.price("NVDA", "02-03", open=100, low=94)
    world.play(
        "frenchie", "02-01",
        buy("KO", 3000, 80), buy("GLD", 3000, 80), buy("BTC-USD", 2500, 80),
        buy("NVDA", 3000, 80, limit=95), at=late,
    )
    world.midnight("02-03")
    assert world.refusals("frenchie") == ["not enough cash when it fills"]
    assert set(world.book("frenchie").positions) == {"KO", "GLD", "BTC-USD"}


def test_a_coin_bought_at_midnight_cannot_spend_a_sale_of_that_afternoon(world):
    """The same late Monday: Wednesday's protective sale comes after the midnight."""
    late = datetime(2027, 2, 2, 3, tzinfo=UTC)
    world.price("KO", "02-03", open=100, low=85)
    world.play(
        "frenchie", "02-01",
        buy("KO", 4000, 90), buy("GLD", 4000, 80), buy("BTC-USD", 3000, 80), at=late,
    )
    world.midnight("02-03")
    assert world.fills("frenchie")[-1][1:3] == ("SELL", "KO")
    assert world.refusals("frenchie") == ["not enough cash when it fills"]


def test_a_character_that_sits_out_keeps_its_book_and_its_protection(world):
    world.play("pincher", "02-01", buy("NEM", 1000, 90))
    world.evening("02-03")
    world.keep(submit(world.season, world.cal, "pincher", day("02-03"), evening(day("02-03")),
                      None, "none of its 7 models answered"))
    absent = world.events[-1]
    assert (absent["status"], absent["why"]) == ("absent", "none of its 7 models answered")
    world.price("NEM", "02-04", open=95, low=80)
    world.evening("02-05")
    assert world.fills("pincher")[-1][1:] == ("SELL", "NEM", 90, "protective")


# --- machines -----------------------------------------------------------------


def machines(world, session, history=None, at=None):
    at = at or evening(day(session))
    world.until(at)
    history = history or (lambda ticker, d: [100.0] * 200)
    return world.keep(run_machines(world.season, world.cal, day(session), at, history))


def rising(*names):
    """A history where these names rose most, the first one most of all."""
    return lambda t, d: [100.0] * 199 + [110.0 - names.index(t) if t in names else 100.0]


def test_momentum_3_buys_then_brings_back_to_equal_parts(world):
    machines(world, "02-01", rising("NVDA", "AMD", "TSLA"))
    world.evening("02-05")
    # 9950 / 3 = 3316.666667 each, fee 1.658333. Cash 50 - 4.975 = 45.025.
    assert world.book("momentum-3").cash == near(45.025)
    world.price("NVDA", "02-09", open=110)
    world.price("AMD", "02-09", open=90)
    machines(world, "02-08", rising("NVDA", "AMD", "MU"))
    world.evening("02-10")
    # Book at the opening: 45.025 + 33.166667 x (110 + 90 + 100) = 9995.025.
    # Each part: 0.995 x 9995.025 / 3 = 3315.016625.
    # TSLA sold whole 3316.666667, fee 1.658333. NVDA cut by 333.316708, fee 1.
    # AMD raised by 330.016625, fee 1. MU bought 3315.016625, fee 1.657508.
    # Cash 45.025 + 3315.008333 + 332.316708 - 331.016625 - 3316.674133 = 44.659283.
    book = world.book("momentum-3")
    assert set(book.positions) == {"NVDA", "AMD", "MU"}
    assert book.cash == near(44.659283, abs=1e-5)
    assert book.positions["NVDA"].shares * 110 == near(3315.016625)
    assert book.positions["AMD"].shares * 90 == near(3315.016625)


def test_buy_and_forget_buys_once(world):
    for session in ("02-01", "02-03", "02-08", "02-17"):
        machines(world, session)
    world.evening("02-19")
    fills = world.fills("buy-and-forget")
    assert len(fills) == 18 and {f[0] for f in fills} == {"02-02"}
    # 9950 / 18 = 552.78 each, so each pays the 1 dollar minimum: 50 - 18 = 32.
    assert world.book("buy-and-forget").cash == near(32)


def test_the_200_goes_in_out_and_does_not_trade_in_between(world):
    up, down = (lambda t, d: [100.0] * 199 + [101.0]), (lambda t, d: [100.0] * 199 + [99.0])
    machines(world, "02-01", up)
    machines(world, "02-03", up)
    machines(world, "02-05", down)
    machines(world, "02-08", down)
    world.midnight("02-10")
    assert world.fills("the-200") == [
        ("02-02", "BUY", "BTC-USD", 100, "machine"),
        ("02-06", "SELL", "BTC-USD", 100, "machine"),
    ]
    # 9950 in, fee 39.80; 9950 out, fee 39.80: 10000 - 79.60.
    assert world.book("the-200").cash == near(9920.40)


def test_the_200_needs_a_close_above_the_average_not_level_with_it():
    assert the_200([100.0] * 200) == []
    assert the_200([1.0] * 50 + [100.0] * 199 + [100.1]) == ["BTC-USD"]
    with pytest.raises(ValueError):
        the_200([100.0] * 199)


def test_momentum_looks_21_trading_days_back_and_ties_keep_the_printed_order():
    history = {t: [100.0] * 22 for t in cast.LISTS["yolo"]}
    history["UBER"] = [500.0] + [100.0] * 21 + [120.0]  # the 500 is one day too old
    history["META"] = [100.0, 100.0, 50.0] + [100.0] * 20  # the 50 is one day too recent
    assert momentum_3(history) == ["UBER", "NVDA", "AMD"]


def test_the_coin_s_draw_is_the_printed_formula(world):
    import random

    formula = 'random.Random("midas-season-2-week-1").sample(list, 5)'
    assert formula in RULES
    printed = list(cast.LISTS["sharp"])
    for week in range(1, 11):
        assert the_coin(week) == random.Random(f"midas-season-2-week-{week}").sample(printed, 5)
    machines(world, "02-08")
    plan = next(e for e in world.events if e["kind"] == "plan" and e["account"] == "the-coin")
    assert plan["wanted"] == the_coin(2)


def test_after_a_monday_holiday_or_a_lost_monday_the_machines_act_on_wednesday(world):
    assert machines(world, "02-15") == []
    machines(world, "02-17")
    machines(world, "02-19")
    world.evening("02-19")
    assert {f[0] for f in world.fills("equal-parts")} == {"02-18"}
    machines(world, "02-24")  # Monday 22 was lost
    world.evening("02-26")
    plans = [e for e in world.events if e["kind"] == "plan" and e["account"] == "the-coin"]
    assert [p["wanted"] for p in plans] == [the_coin(3), the_coin(4)]


def test_a_late_session_does_not_make_the_200_lose_its_first_order(world):
    up = lambda t, d: [100.0] * 199 + [101.0]  # noqa: E731
    machines(world, "02-01", up, at=datetime(2027, 2, 2, 3, tzinfo=UTC))
    machines(world, "02-03", up)
    world.midnight("02-04")
    assert world.fills("the-200") == [("02-03", "BUY", "BTC-USD", 100, "machine")]


# --- prices: frozen names, splits, once and for all ----------------------------


def test_a_missing_price_freezes_that_name_alone_until_released(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90), buy("AMD", 1000, 90))
    world.missing("NVDA", "02-03")
    world.price("NVDA", "02-04", open=50, low=50, close=50)  # would have triggered
    world.play("yolo", "02-03", sell("NVDA"), sell("AMD"))
    world.evening("02-05")
    assert world.refusals("yolo") == ["the name is frozen"]
    assert set(world.book("yolo").positions) == {"NVDA"}
    assert world.worth("yolo") == near(9996 + 1000 - 1000 + 1)  # NVDA still at 100
    world.keep(release(world.season, "NVDA", day("02-05"), "checked"))
    world.level("NVDA", "02-08", 60)
    world.evening("02-08")
    assert world.fills("yolo")[-1] == ("02-08", "SELL", "NVDA", 60, "protective-opening")


@pytest.mark.parametrize("bad", [
    dict(open=100, high=90, low=80, close=85), dict(open=100, high=100, low=0, close=100),
    dict(open=100, high=100, low=float("nan"), close=100), dict(open=100),
])
def test_a_price_that_contradicts_itself_freezes_the_name(world, bad):
    world.changed["NVDA", day("02-03")] = bad
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"}


def test_a_name_frozen_since_the_first_day_can_neither_be_bought_nor_stop_the_machines(world):
    world.missing("NVDA", "02-01")
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    machines(world, "02-01", rising("AMD", "TSLA", "MU"))
    world.keep(release(world.season, "NVDA", day("02-01"), "checked"))
    world.play("frenchie", "02-01", buy("NVDA", 1000, 90))  # still no close to measure from
    assert world.refusals("yolo") == world.refusals("frenchie") == ["the name is frozen"]
    world.play("yolo", "02-03", buy("NVDA", 1000, 90))
    world.evening("02-05")
    assert world.fills("yolo") == [("02-04", "BUY", "NVDA", 100, "order")]


def test_a_machine_leaves_a_frozen_name_s_share_in_cash(world):
    world.keep(freeze(world.season, "GLD", day("02-01"), "looks wrong"))
    machines(world, "02-01")
    world.evening("02-03")
    book = world.book("equal-parts")
    # Four parts of 9950 / 5 = 1990, four 1 dollar fees, the fifth part in cash.
    assert set(book.positions) == {"SLV", "NEM", "FCX", "USO"}
    assert book.cash == near(10000 - 4 * 1991)


def test_a_day_whose_prices_have_not_arrived_is_not_a_day_of_frozen_names(world):
    late = {("stocks", day("02-02"))}
    bars = lambda t, d: None if ("stocks", d) in late and not cast.is_crypto(t) else world.bars(t, d)  # noqa: E731
    with pytest.raises(PricesNotReady):
        settle(world.season, world.cal, bars, evening(day("02-03")))


def test_a_split_changes_the_shares_not_the_value(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    world.play("yolo", "02-03", buy("NVDA", 1000, 85, limit=95))
    before = world.worth("yolo")
    world.splits[day("02-04")] = {"NVDA": 10.0}
    world.level("NVDA", "02-04", 10.0)
    world.price("NVDA", "02-05", open=10, low=9.4, close=9.4)
    world.midnight("02-04")
    held = world.book("yolo").positions["NVDA"]
    assert (held.shares, held.stop) == (near(100), near(9))
    assert world.worth("yolo") == near(before)
    world.evening("02-05")
    assert world.fills("yolo")[-1][3] == near(9.5)


def test_a_price_corrected_later_changes_nothing_already_saved(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    world.evening("02-05")
    saved = dump(world.events)
    world.price("NVDA", "02-02", open=50)  # the supplier changes its mind
    assert world.evening("02-05") == []
    assert dump(world.events) == saved
    assert replay(parse(saved)) == world.season


# --- score --------------------------------------------------------------------


def test_the_week_counts_from_the_previous_week_and_crypto_from_thursday(world):
    world.play("satoshi", "02-01", buy("BTC-USD", 2000, 80))
    world.level("BTC-USD", "02-05", 150)  # Friday: next week's news
    world.evening("02-05")
    # 20 coins, fee 8: 9992, -0.08%. Next week 7992 + 20 x 150 = 10992:
    # +10.01% on the week (10992 / 9992), +9.92% on the season.
    world.evening("02-12")
    first, second = world.season.scores
    assert (first["week_score"]["satoshi"], first["season_score"]["satoshi"]) == (-0.08, -0.08)
    assert (second["week_score"]["satoshi"], second["season_score"]["satoshi"]) == (10.01, 9.92)
    assert first["duels"]["satoshi"] == "the-200" and second["duels"]["satoshi"] == "satoshi"
    assert second["ranking"][0] == "satoshi" and second["first"] == ["satoshi"]


def test_a_tied_week_goes_to_the_better_season_and_a_level_season_is_a_draw(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 80))
    world.level("NVDA", "02-04", 120)
    world.evening("02-05")
    world.evening("02-12")
    second = world.season.scores[1]
    assert set(second["week_score"].values()) == {0.0}
    assert second["duels"]["yolo"] == "yolo"  # 0.00 each this week, ahead on the season
    assert second["duels"]["eddie"] is None
    assert second["first"] == ["yolo"]
    assert second["last"] == ["eddie", "satoshi", "gold", "sharp", "frenchie", "pincher"]
    assert final_duels(world.season)["yolo"] == "yolo"

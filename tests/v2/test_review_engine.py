"""The defects an independent review reproduced on 28 December 2026: engine.

Regression: a392c080f (the first version of season 2). See each test.
"""

import math
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.v2.helpers import World, buy, day, evening, move, sell
from v2.duel import cast
from v2.duel.calendar import SEASON_2
from v2.duel.engine import (
    PricesNotReady,
    freeze,
    open_season,
    run_machines,
    settle,
    settle_for_session,
    submit,
)
from v2.duel.ledger import LedgerError, append, dump, load, parse

near = pytest.approx
ROOT = Path(__file__).parents[2]
LATE_MONDAY = datetime(2027, 2, 2, 2, tzinfo=UTC)


@pytest.fixture
def world():
    return World()


# --- 1. a retry after midnight UTC, and a cryptocurrency day that is late -------


def without(world, absent):
    """The world's prices, minus one day of cryptocurrencies that has not arrived."""
    return lambda t, d: None if cast.is_crypto(t) and d == absent else world.bars(t, d)


def test_a_session_retried_after_midnight_does_not_need_that_day_s_crypto(world):
    bars = without(world, day("02-01"))
    season, _ = settle_for_session(world.season, SEASON_2, bars, day("02-01"), LATE_MONDAY)
    assert season.settled.key == "2027-02-01 stocks"
    orders = {"orders": [buy("BTC-USD", 1000, 90), buy("KO", 1000, 90)]}
    season, new = submit(season, SEASON_2, "frenchie", day("02-01"), LATE_MONDAY, orders)
    assert [e["day"] for e in new if e["kind"] == "order"] == ["2027-02-03", "2027-02-02"]


def test_the_retry_sees_exactly_what_the_evening_saw(world):
    world.price("BTC-USD", "02-01", open=100, close=140)  # known after midnight only
    evening_season, _ = settle_for_session(
        world.season, SEASON_2, world.bars, day("02-01"), evening(day("02-01")))
    late_season, _ = settle_for_session(
        world.season, SEASON_2, world.bars, day("02-01"), LATE_MONDAY)
    assert late_season == evening_season


def test_a_late_crypto_day_makes_the_session_wait_not_play_on_old_prices(world):
    """Wednesday evening, Tuesday's cryptocurrencies are missing: 3 sessions in 15
    in December 2026. Nothing is played; when they arrive in the night, it is."""
    world.play("satoshi", "02-01", buy("BTC-USD", 1000, 90))
    wednesday, night = day("02-03"), datetime(2027, 2, 4, 6, 6, tzinfo=UTC)
    with pytest.raises(PricesNotReady):
        settle_for_session(world.season, SEASON_2, without(world, day("02-02")), wednesday,
                           evening(wednesday))
    season, _ = settle_for_session(world.season, SEASON_2, world.bars, wednesday, night)
    submit(season, SEASON_2, "satoshi", wednesday, night, {"orders": [sell("BTC-USD")]})


def test_one_absent_coin_is_frozen_two_mean_wait(world):
    world.missing("BTC-USD", "02-02")
    world.evening("02-03")
    assert set(world.season.frozen) == {"BTC-USD"}
    world.missing("ETH-USD", "02-04")
    world.missing("SOL-USD", "02-04")
    with pytest.raises(PricesNotReady):
        world.evening("02-05")


def test_a_half_delivered_day_is_not_a_day_of_frozen_names(world):
    absent = set([t for t in cast.UNIVERSE if not cast.is_crypto(t)][:30])
    bars = lambda t, d: None if t in absent and d == day("02-02") else world.bars(t, d)  # noqa: E731
    with pytest.raises(PricesNotReady):
        settle(world.season, SEASON_2, bars, evening(day("02-03")))


# --- 2. the ledger and unusual characters ---------------------------------------


@pytest.mark.parametrize("odd", ["\u2028", "\u2029", "\x85", "\ud83d", "\x0b", "\r\n", "é😀"])
def test_no_character_can_break_the_ledger(world, tmp_path, odd):
    path = tmp_path / "ledger.jsonl"
    world.play("yolo", "02-01", {**buy("NVDA", 1000, 90), "why": f"to the moon{odd}now"})
    append(path, world.events)
    assert load(path) == world.season
    assert odd in next(e for e in parse(path.read_text()) if e["kind"] == "order")["why"]


# --- 6. two programs saving at once ----------------------------------------------------


def test_two_programs_saving_at_once_lose_nothing(world, tmp_path, monkeypatch):
    import v2.duel.ledger as ledger

    path, at = tmp_path / "ledger.jsonl", evening(day("02-01"))
    world.evening("02-01")
    append(path, world.events)
    each = [submit(world.season, SEASON_2, c, day("02-01"), at, {"orders": []})[1]
            for c in cast.CHARACTERS]
    real = ledger.replay
    monkeypatch.setattr(ledger, "replay", lambda e: (time.sleep(0.05), real(e))[1])
    threads = [threading.Thread(target=append, args=(path, new)) for new in each]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    saved = [e["account"] for e in parse(path.read_text()) if e["kind"] == "session"]
    assert sorted(saved) == sorted(cast.CHARACTERS)
    assert {p.name for p in tmp_path.iterdir()} == {"ledger.jsonl"}  # nothing left beside it


def test_a_lock_that_is_never_released_is_an_error_not_a_wait_for_ever(tmp_path, monkeypatch):
    import v2.duel.ledger as ledger

    monkeypatch.setattr(ledger, "LOCK_SECONDS", 0.2)
    events = open_season(SEASON_2)[1]
    with ledger.locked(tmp_path), pytest.raises(LedgerError, match="another program"):
        append(tmp_path / "ledger.jsonl", events)


# --- 7. a split that rewrites the days before it ------------------------------------------


@pytest.mark.parametrize("restated", [True, False])
def test_a_split_known_before_the_previous_day_is_settled_loses_no_money(world, restated):
    """Split on Friday; on Friday evening the supplier has already divided Thursday."""
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.play("yolo", "02-03")
    world.splits[day("02-05")] = {"NVDA": 10.0}
    if restated:
        world.level("NVDA", "01-01", 10.0)
    world.level("NVDA", "02-05", 10.0)
    world.evening("02-05")
    assert len(world.fills("yolo")) == 1
    assert world.worth("yolo") == near(9998)
    assert world.book("yolo").positions["NVDA"].shares == near(400)


def test_when_nobody_can_tell_which_unit_a_price_is_in_the_name_is_frozen(world):
    """100 before a 2-for-1 split, then 65: a fall of 35%, or a price already halved
    beside older ones that are not? The store can hold both units for some days."""
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.play("yolo", "02-03")
    world.splits[day("02-05")] = {"NVDA": 2.0}
    world.level("NVDA", "02-04", 65.0)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"} and len(world.fills("yolo")) == 1
    assert world.worth("yolo") == near(9998)  # 80 shares at the last sound price, halved


def test_a_big_move_on_the_day_of_a_split_is_only_a_big_move(world):
    world.play("yolo", "02-01", buy("NVDA", 4000, 70))
    world.splits[day("02-04")] = {"NVDA": 2.0}
    world.level("NVDA", "02-04", 64.0)
    world.evening("02-05")
    assert world.season.frozen == {} and world.book("yolo").positions["NVDA"].shares == near(80)


# --- 10. one purse, coins at midnight and stocks in the afternoon -----------------------------


def late(d):
    return datetime.combine(day(d) + timedelta(days=1), datetime.min.time().replace(hour=2), UTC)


def test_a_coin_sold_at_midnight_pays_for_that_afternoon_s_stock(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("ETH-USD", 3900, 75))
    world.price("KO", "02-10", open=100, low=94, close=100)
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 3500, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    # Cash 10000 - 4016 - 3915.60 = 2068.40; coin sold 4000 - 16 = 3984: 6052.40;
    # KO 3500 at 95, fee 1.75: 2550.65.
    assert world.refusals("frenchie") == []
    assert world.fills("frenchie")[-2:] == [
        ("02-10", "SELL", "BTC-USD", 100, "order"), ("02-10", "BUY", "KO", 95, "waiting")]
    assert world.book("frenchie").cash == near(2550.65)


def test_the_stock_it_paid_for_still_has_its_protective_sale_that_day(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("ETH-USD", 3900, 75))
    world.price("KO", "02-10", open=100, low=89, close=100)
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 3500, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    assert world.fills("frenchie")[-1] == ("02-10", "SELL", "KO", 90, "protective")
    # 3500 / 95 = 36.842105 shares, sold for 3315.789474, fee 1.657895.
    assert world.book("frenchie").cash == near(2550.65 + 3315.789474 - 1.657895)


def test_a_coin_that_opens_below_its_protection_pays_too(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 90), buy("ETH-USD", 3900, 75))
    world.price("BTC-USD", "02-10", open=80)
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", buy("KO", 3500, 90, limit=95))
    world.midnight("02-10")
    assert world.refusals("frenchie") == []
    assert world.fills("frenchie")[-1][1:3] == ("BUY", "KO")


def test_a_coin_sold_at_midnight_frees_its_place_among_the_five(world):
    five = ["AAPL", "PG", "JNJ", "WMT"]
    world.play("frenchie", "02-01", buy("BTC-USD", 1000, 75), *[buy(t, 1000, 75) for t in five])
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 1000, 90, limit=95), at=late("02-08"))
    world.price("KO", "02-10", open=100, low=94)
    world.midnight("02-10")
    assert world.refusals("frenchie") == []
    assert set(world.book("frenchie").positions) == {*five, "KO"}


def test_a_purchase_on_hold_that_will_surely_fail_blocks_nothing_that_evening(world):
    """Only a coin crashing at midnight could pay for KO: that is no reason to
    refuse, the same evening, the order that takes its place among the five."""
    held = ["BTC-USD", "AAPL", "PG", "JNJ"]
    world.play("frenchie", "02-01", *[buy(t, 2300, 75) for t in held])
    world.play("frenchie", "02-08", buy("KO", 2000, 90, limit=95), at=late("02-08"))
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-10", buy("WMT", 500, 90))
    assert [e["ticker"] for e in world.events if e["kind"] == "hold"] == ["KO"]
    world.evening("02-12")
    assert world.refusals("frenchie") == ["not enough cash when it fills"]
    assert set(world.book("frenchie").positions) == {*held, "WMT"}


def test_a_purchase_on_hold_that_should_fill_keeps_its_place(world):
    four = ["AAPL", "PG", "JNJ", "WMT"]
    world.play("frenchie", "02-01", buy("BTC-USD", 2300, 75), *[buy(t, 1900, 75) for t in four])
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 2000, 90, limit=95), at=late("02-08"))
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-10", buy("HD", 100, 90))
    assert world.refusals("frenchie") == ["more than five holdings"]
    world.evening("02-12")
    assert set(world.book("frenchie").positions) == {*four, "KO"}


def test_a_frozen_coin_keeps_no_cash_aside(world):
    world.play("frenchie", "02-01", buy("AAPL", 3900, 75), buy("KO", 2000, 75))
    world.price("PG", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", buy("BTC-USD", 3900, 75), buy("PG", 3500, 90, limit=95),
               at=late("02-08"))
    world.keep(freeze(world.season, "BTC-USD", day("02-09"), "odd"))
    world.midnight("02-10")
    assert world.fills("frenchie")[-1][1:3] == ("BUY", "PG")
    assert world.refusals("frenchie") == ["the name is frozen"]
    assert held_back(world) == []


def held_back(world):
    return [e["ticker"] for e in world.events if e["kind"] == "hold"]


def coins_and_stock(world, *orders, stop=75):
    """Holds 4000 of bitcoin and 3900 of ether, cash 2068.40. `orders` come from a
    session saved after midnight, so coins and waiting stocks meet on Wednesday 10."""
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, stop), buy("ETH-USD", 3900, stop))
    world.play("frenchie", "02-08", *orders, at=late("02-08"))


def test_midnight_s_purchase_and_sale_both_count_before_the_stock(world):
    # 2068.40 - 1506 for LTC + 3984 from BTC = 4546.40: enough for KO.
    coins_and_stock(world, sell("BTC-USD"), buy("LTC-USD", 1500, 75), buy("KO", 2000, 90, limit=95))
    world.price("KO", "02-10", open=100, low=94)
    world.midnight("02-10")
    assert set(world.book("frenchie").positions) == {"ETH-USD", "LTC-USD", "KO"}


def test_a_coin_that_needs_the_coin_sold_still_comes_first(world):
    # 1982 + 3984 - 4005.96 for ETH = 1960.04: KO would fit before, not after.
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("AAPL", 4000, 75))
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("ETH-USD", 3990, 75),
               buy("KO", 1975, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    assert set(world.book("frenchie").positions) == {"AAPL", "ETH-USD"}


def test_purchases_on_hold_keep_their_turn(world):
    # BTC sold at 60: 2068.40 + 2390.40 = 4458.80. KO first, then not enough for PG.
    coins_and_stock(world, sell("BTC-USD"), buy("KO", 3500, 90, limit=95), buy("PG", 2000, 90, limit=95))
    world.price("BTC-USD", "02-10", open=60)
    for t in ("KO", "PG"):
        world.price(t, "02-10", open=100, low=94)
    world.midnight("02-10")
    assert held_back(world) == ["KO", "PG"]
    assert set(world.book("frenchie").positions) == {"ETH-USD", "KO"}


def test_a_purchase_on_hold_that_opened_below_its_protection_is_sold_at_once(world):
    coins_and_stock(world, sell("BTC-USD"), buy("KO", 3500, 90, limit=95))
    world.price("KO", "02-10", open=80, low=78)
    world.midnight("02-10")
    assert [f[1:] for f in world.fills("frenchie")[-2:]] == [
        ("BUY", "KO", 80, "waiting"), ("SELL", "KO", 80, "protective-opening")]


def test_a_stock_sold_at_the_opening_and_a_coin_at_midnight_pay_together(world):
    # Cash 81.05, coin 3984, stock 3758.12: KO and PG, 3901.95 each, need all three.
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("AAPL", 4000, 95), buy("JNJ", 1900, 75))
    world.price("AAPL", "02-10", open=94, low=94)
    for t in ("KO", "PG"):
        world.price(t, "02-10", open=100, low=94)
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 3900, 90, limit=95),
               buy("PG", 3900, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    assert held_back(world) == ["KO", "PG"]
    assert set(world.book("frenchie").positions) == {"JNJ", "KO", "PG"}


def test_a_protective_sale_later_that_day_does_not_pay_for_the_purchase_before_it(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("AAPL", 4000, 95))
    world.price("AAPL", "02-10", open=100, low=94)
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", buy("KO", 3000, 90, limit=95))
    world.midnight("02-10")
    assert held_back(world) == ["KO"]
    assert world.refusals("frenchie") == ["not enough cash when it fills"]


@pytest.mark.parametrize(("usd", "after"), [(1500, ("held", 80)), (3900, ("sold", 97))])
def test_a_purchase_on_hold_and_the_protection_of_what_was_held(world, usd, after):
    """Filled: one holding, the new protection. Refused: the old one, reached, sells."""
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("KO", 50, 97), buy("AAPL", 4000, 75))
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("PG", 2000, 90, limit=95),
               buy("KO", usd, 80, limit=95), at=late("02-08"))
    world.price("BTC-USD", "02-10", open=50)  # 1932 + 1992 = 3924; - 2001 = 1923
    world.price("PG", "02-10", open=100, low=94)
    world.price("KO", "02-10", open=100, low=94)
    world.midnight("02-10")
    held = world.book("frenchie").positions.get("KO")
    assert (("held", held.stop) if held else ("sold", world.fills("frenchie")[-1][3])) == after


def test_nothing_is_put_on_hold_on_the_last_day(world):
    world.play("frenchie", "04-05", buy("BTC-USD", 4000, 75), buy("ETH-USD", 3900, 75))
    world.play("frenchie", "04-07", buy("KO", 3000, 90, limit=95))
    world.price("KO", "04-09", open=100, low=94)
    world.midnight("04-09")
    assert held_back(world) == [] and world.book("frenchie").orders == []
    assert world.refusals("frenchie") == ["not enough cash when it fills"]


def test_a_frozen_coin_with_a_protection_puts_nothing_on_hold(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("AAPL", 4000, 75))
    world.evening("02-03")
    world.keep(freeze(world.season, "BTC-USD", day("02-03"), "odd"))
    world.price("KO", "02-05", open=100, low=94)
    world.play("frenchie", "02-03", buy("KO", 3000, 90, limit=95))
    world.evening("02-05")
    assert held_back(world) == [] and world.refusals("frenchie") == ["not enough cash when it fills"]


def test_a_coin_bought_with_a_coin_sold_comes_before_the_stock(world):
    """Midnight comes first: the coin takes the money, the afternoon's stock goes without."""
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("AAPL", 4000, 75))
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("ETH-USD", 3950, 75),
               buy("LTC-USD", 1500, 75), buy("KO", 800, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    # Cash 1982; + 3984 = 5966; - 3965.80 - 1506 = 494.20. Not enough for 801.
    assert world.refusals("frenchie") == ["not enough cash when it fills"]
    assert set(world.book("frenchie").positions) == {"AAPL", "ETH-USD", "LTC-USD"}


# --- 11, 12 and the small ones ---------------------------------------------------------------


@pytest.mark.parametrize("broken", [lambda: [], lambda: 1 / 0])
def test_one_broken_history_stops_one_machine_only(world, broken):
    session = day("02-01")
    world.evening("02-01")
    history = lambda t, d: broken() if t == "RKLB" else [100.0] * 199 + [101.0]  # noqa: E731
    new = world.keep(run_machines(world.season, SEASON_2, session, evening(session), history))
    assert {e["account"] for e in new if e["kind"] == "plan"} == set(cast.MACHINES) - {"momentum-3"}
    absent = next(e for e in new if e.get("status") == "absent")
    assert absent["account"] == "momentum-3" and absent["why"]
    # It tries again at the next session.
    world.evening("02-03")
    fine = lambda t, d: [100.0] * 200  # noqa: E731
    new = world.keep(run_machines(world.season, SEASON_2, day("02-03"), evening(day("02-03")), fine))
    assert "momentum-3" in {e["account"] for e in new if e["kind"] == "plan"}


@pytest.mark.parametrize("answer", [["x"], "buy", 3, {"orders": "all"}, {"thought": "hm"}])
def test_an_unreadable_answer_is_recorded_not_a_crash(world, answer):
    world.evening("02-01")
    new = world.keep(submit(world.season, SEASON_2, "yolo", day("02-01"), evening(day("02-01")), answer))
    assert [e["kind"] for e in new] == ["session", "refuse"]
    assert new[1]["reason"] == "the answer is not a list of orders"
    assert new[1]["order"] == answer
    parse(dump(new))


@pytest.mark.parametrize("limit", [0, False, "", "none", -5, [], "95 dollars"])
def test_a_waiting_price_that_is_not_one_never_becomes_a_purchase_at_the_opening(world, limit):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90, limit=limit))
    assert world.refusals("yolo") == ["the waiting price is not a price"]
    world.evening("02-03")
    assert world.fills("yolo") == []


def test_a_refused_order_is_recorded_as_given_whatever_is_in_it(world):
    given = dict(action="BUY", ticker="NVDA", usd="lots", stop=[1, {"a": None}], mood="reckless", why="x" * 900)
    world.play("yolo", "02-01", given, {"usd": math.inf})
    first, second = (e["order"] for e in world.events if e["kind"] == "refuse")
    assert first == given
    assert "Infinity" in second  # what JSON cannot hold is kept as text
    world.play("yolo", "02-03", {"why": "x" * 50_000})
    assert len([e for e in world.events if e["kind"] == "refuse"][-1]["order"]) == 4000
    parse(dump(world.events))


# --- decisions of 28 December: ties, holidays, lost sessions, two prices, frozen sales ---------


def first_and_last(world):
    return [(s["forfeit"]["first"], s["forfeit"]["last"]) for s in world.season.scores]


def test_a_level_first_week_is_drawn_by_the_printed_formula(world):
    import random

    rules = (ROOT / "v2/RULES.md").read_text("utf-8")
    assert 'random.Random("midas-season-2-week-1-first").choice(tied)' in rules
    world.evening("02-05")
    names = list(cast.CHARACTERS)
    first = random.Random("midas-season-2-week-1-first").choice(names)
    others = [c for c in names if c != first]
    last = random.Random("midas-season-2-week-1-last").choice(others)
    assert first_and_last(world) == [(first, last)] and first != last


def test_a_place_held_is_kept_until_strictly_overtaken(world):
    world.play("sharp", "02-01", buy("AAPL", 1000, 80))
    world.play("gold", "02-01", buy("GLD", 1000, 80))
    world.level("AAPL", "02-04", 120)
    world.level("GLD", "02-04", 90)
    world.evening("02-05")
    assert first_and_last(world) == [("sharp", "gold")]
    world.play("eddie", "02-05", buy("KO", 1000, 80))
    world.level("KO", "02-10", 120)
    world.evening("02-12")
    assert first_and_last(world)[1][0] == "eddie"


def test_nobody_is_both_first_and_last(world, monkeypatch):
    import v2.duel.engine as engine

    monkeypatch.setattr(engine, "FORFEIT_SEED", "the same draw at both ends")
    world.evening("02-05")
    assert len(set(first_and_last(world)[0])) == 2


def test_two_level_weeks_do_not_draw_twice(world):
    world.evening("02-19")
    assert len(world.season.scores) == 3 and len(set(first_and_last(world))) == 1


def test_a_tie_with_the_holder_leaves_the_holder_in_place():
    from v2.duel.engine import forfeit_place

    names = list(cast.CHARACTERS)
    assert forfeit_place("first", 4, ["eddie", "sharp"], "sharp") == "sharp"
    assert forfeit_place("first", 4, ["eddie"], "sharp") == "eddie"
    drawn = forfeit_place("last", 4, ["eddie", "sharp"], "gold")
    assert drawn == __import__("random").Random("midas-season-2-week-4-last").choice(["eddie", "sharp"])
    assert {forfeit_place("first", w, names, None) for w in range(1, 11)} <= set(names)


def test_the_200_rests_on_the_holiday_too(world):
    session = day("02-15")
    world.evening("02-15")
    up = lambda t, d: [100.0] * 199 + [101.0]  # noqa: E731
    assert run_machines(world.season, SEASON_2, session, evening(session), up)[1] == []


def test_a_waiting_purchase_expires_on_time_even_if_that_session_is_lost(world):
    world.price("NVDA", "02-04", open=97, low=91)
    world.price("BTC-USD", "02-04", open=97, low=91)
    orders = [buy("NVDA", 1000, 90, limit=95), buy("BTC-USD", 1000, 90, limit=95)]
    world.play("frenchie", "02-01", *orders)
    world.evening("02-05")  # nobody played on Wednesday 3
    assert world.fills("frenchie") == []


def test_buying_more_below_the_old_protection_on_the_day_both_are_reached(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 97))
    world.play("yolo", "02-03", buy("NVDA", 1000, 80, limit=95))
    world.price("NVDA", "02-04", open=100, low=94, close=100)
    world.evening("02-05")
    # 97 was reached on the way down, but the purchase counts first: one holding,
    # 10 + 1000 / 95 = 20.526316 shares, protected at 80, not sold.
    held = world.book("yolo").positions["NVDA"]
    assert (held.shares, held.stop) == (near(20.526316), 80)


def test_a_sale_dropped_because_of_a_freeze_must_be_ordered_again(world):
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    world.play("yolo", "02-03", sell("NVDA"))
    world.missing("NVDA", "02-04")
    world.evening("02-05")
    assert world.refusals("yolo") == ["the name is frozen"]
    from v2.duel.engine import release

    world.keep(release(world.season, "NVDA", day("02-05"), "checked"))
    world.evening("02-10")
    assert len(world.fills("yolo")) == 1  # nothing sold by itself
    world.play("yolo", "02-10", sell("NVDA"))
    world.evening("02-12")
    assert world.fills("yolo")[-1][:3] == ("02-11", "SELL", "NVDA")


@pytest.mark.parametrize("said", [
    "whoever held that place the week before keeps it", "The-200 included",
    "even if that session is lost", "must be ordered again", "one new protective price",
])
def test_the_rules_say_so(said):
    text = re.sub(r"\s+", " ", (ROOT / "v2/RULES.md").read_text("utf-8"))
    assert said in text


# --- the second review of 28 December -------------------------------------------------------
# Regression: 7f6088a27, for every test below.


def on_friday(world):
    """Holds bitcoin and ether, cash 2068.40; bitcoin is sold at Friday's midnight."""
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 90), buy("ETH-USD", 3900, 75))
    world.price("BTC-USD", "02-05", open=85)


def test_a_friday_score_never_waits_for_a_purchase(world):
    """KO closes at 120: on hold, its gain would have been missing from the score."""
    on_friday(world)
    world.price("KO", "02-05", open=100, low=90.5, close=120)
    world.play("frenchie", "02-03", buy("KO", 3500, 90, limit=95))
    world.evening("02-05")
    assert held_back(world) == []
    assert world.refusals("frenchie") == ["not enough cash when it fills"]
    before = world.season.scores[-1]["values"]["frenchie"]
    world.midnight("02-05")
    assert [f[2] for f in world.fills("frenchie")] == ["BTC-USD", "ETH-USD", "BTC-USD"]
    assert before == near(10000 - 16 - 15.6)


def test_a_protective_sale_on_a_friday_is_in_that_friday_s_score(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("KO", 2000, 95), buy("AAPL", 3900, 75))
    world.price("KO", "02-05", open=100, low=80, close=82)
    world.play("frenchie", "02-03", buy("KO", 1500, 79, limit=88))
    world.evening("02-05")
    assert world.fills("frenchie")[-1] == ("02-05", "SELL", "KO", 95, "protective")
    assert "KO" not in world.book("frenchie").positions


def test_a_friday_purchase_that_the_cash_covers_still_fills(world):
    on_friday(world)
    world.price("KO", "02-05", open=100, low=94)
    world.play("frenchie", "02-03", buy("KO", 2000, 90, limit=95))
    world.evening("02-05")
    assert world.fills("frenchie")[-1][1:3] == ("BUY", "KO")


def test_a_purchase_no_midnight_could_pay_for_is_refused_and_the_sale_done_at_once(world):
    # Cash 64.05; bitcoin, 10 coins, cannot bring more than 750 below its protection.
    world.play("frenchie", "02-01", buy("BTC-USD", 1000, 75), buy("KO", 2000, 95),
               buy("AAPL", 3900, 75), buy("PG", 3000, 75))
    world.price("KO", "02-10", open=100, low=80, close=82)
    world.play("frenchie", "02-08", buy("KO", 1500, 79, limit=88))
    world.evening("02-10")
    assert held_back(world) == []
    assert world.refusals("frenchie") == ["not enough cash when it fills"]
    assert world.fills("frenchie")[-1] == ("02-10", "SELL", "KO", 95, "protective")


def test_a_coin_order_too_late_for_the_season_is_refused_alone(world):
    at = datetime(2027, 4, 8, 2, tzinfo=UTC)
    world.play("satoshi", "04-05", buy("ETH-USD", 1000, 90))
    new = world.play("satoshi", "04-07", buy("BTC-USD", 1000, 90), sell("ETH-USD"), at=at)
    assert [e["kind"] for e in new] == ["session", "refuse", "refuse"]
    new = world.play("frenchie", "04-07", buy("BTC-USD", 1000, 90), buy("KO", 1000, 90), at=at)
    assert [(e["kind"], e.get("reason")) for e in new] == [
        ("session", None), ("refuse", "the season ends before it could fill"), ("order", None)]
    world.evening("04-09")
    assert world.fills("frenchie")[-1][:3] == ("04-08", "BUY", "KO")


def test_a_split_announced_long_before_freezes_nothing_on_the_first_day(world):
    world.splits[day("03-10")] = {"NVDA": 4.0}
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    world.evening("02-03")
    assert world.season.frozen == {} and world.refusals("yolo") == []
    assert world.book("yolo").positions["NVDA"].shares == near(10)


@pytest.mark.parametrize("fall", [83.0, 80.0, 120.0])
def test_a_real_move_before_a_split_is_a_move(world, fall):
    world.splits[day("02-18")] = {"NVDA": 2.0}
    world.play("yolo", "02-01", buy("NVDA", 4000, 72))
    world.level("NVDA", "02-04", fall)
    world.evening("02-05")
    assert world.season.frozen == {} and world.season.closes["NVDA"] == fall


def test_a_release_holds(world):
    from v2.duel.engine import release

    world.splits[day("02-18")] = {"NVDA": 2.0}
    world.play("yolo", "02-01", buy("NVDA", 4000, 70))
    world.level("NVDA", "02-04", 65.0)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"}
    friday = day("02-05")
    world.keep(release(
        world.season, "NVDA", friday, "checked", world.splits, "real move", (friday, 65.0)))
    world.evening("02-12")
    assert world.season.frozen == {} and world.season.closes["NVDA"] == 65
    # The doubt is back for the next surprise: a release is not a pass for ever.
    world.level("NVDA", "02-15", 40.0)
    world.evening("02-17")
    assert set(world.season.frozen) == {"NVDA"}


def test_a_release_does_not_hide_a_price_already_divided(world):
    from v2.duel.engine import release

    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.evening("02-03")
    world.keep(freeze(world.season, "NVDA", day("02-03"), "odd"))
    world.keep(release(world.season, "NVDA", day("02-03"), "checked"))
    world.splits[day("02-05")] = {"NVDA": 10.0}
    world.level("NVDA", "01-01", 10.0)
    world.evening("02-05")
    assert world.worth("yolo") == near(9998) and len(world.fills("yolo")) == 1


def test_two_splits_ahead_one_already_in_the_prices(world):
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.play("yolo", "02-03")
    world.splits = {day("02-05"): {"NVDA": 4.0}, day("03-10"): {"NVDA": 10.0}}
    world.level("NVDA", "01-01", 25.0)
    world.evening("02-05")
    assert world.worth("yolo") == near(9998) and world.season.frozen == {}
    thursday = next(e for e in world.events if e["kind"] == "close" and e["day"] == "2027-02-04")
    assert thursday["closes"]["NVDA"] == near(100)


def test_a_first_price_already_divided_beside_older_ones_that_are_not_is_frozen(world):
    world.splits[day("03-10")] = {"NVDA": 10.0}
    world.level("NVDA", "02-01", 10.0)
    world.evening("02-01")
    assert set(world.season.frozen) == {"NVDA"}


def test_a_protection_moved_at_midnight_counts_in_what_midnight_can_pay(world):
    # Cash 181: with the old protection at 75 bitcoin brings at most 3000, not enough.
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("PG", 3900, 75), buy("AAPL", 1900, 75))
    world.price("BTC-USD", "02-10", open=96)
    world.price("KO", "02-10", open=100, low=94)
    world.play("frenchie", "02-08", move("BTC-USD", 97), buy("KO", 3500, 90, limit=95), at=late("02-08"))
    world.midnight("02-10")
    assert [f[1:3] for f in world.fills("frenchie")[-2:]] == [("SELL", "BTC-USD"), ("BUY", "KO")]


def test_a_name_frozen_while_its_purchase_is_on_hold_is_neither_bought_nor_sold(world):
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 75), buy("KO", 50, 97), buy("AAPL", 4000, 75))
    world.play("frenchie", "02-08", sell("BTC-USD"), buy("KO", 3900, 80, limit=95), at=late("02-08"))
    world.price("KO", "02-10", open=100, low=94)
    world.evening("02-10")
    assert held_back(world) == ["KO"]
    world.keep(freeze(world.season, "KO", day("02-10"), "odd"))
    world.midnight("02-10")
    assert world.refusals("frenchie") == ["the name is frozen"]
    assert world.fills("frenchie")[-1][2] == "BTC-USD"
    assert world.book("frenchie").positions["KO"].stop == 97


# --- the third review: a release says which unit the price is in ------------------------------
# Regression: 988a92e44, for every test below.


@pytest.fixture
def both_units(world):
    """Split 10-for-1 on Wednesday 10. The store holds 100 up to Wednesday 3 and 10
    from Thursday 4: NVDA is frozen that Thursday."""
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.play("yolo", "02-03")
    world.splits[day("02-10")] = {"NVDA": 10.0}
    world.level("NVDA", "02-04", 10.0)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"}
    return world


def test_a_release_as_already_divided_keeps_the_money(both_units):
    from v2.duel.engine import release

    world = both_units
    world.keep(release(world.season, "NVDA", day("02-05"), "ok", world.splits, "already divided"))
    world.evening("02-08")
    assert world.season.frozen == {} and world.season.closes["NVDA"] == near(100)
    world.evening("02-12")
    assert world.season.frozen == {} and world.season.closes["NVDA"] == near(10)
    assert world.worth("yolo") == near(9998) and len(world.fills("yolo")) == 1


def test_a_release_without_the_unit_is_refused_while_a_split_is_ahead(both_units):
    from v2.duel.engine import release

    world = both_units
    for unit in (None, "checked"):
        with pytest.raises(ValueError, match="already divided"):
            release(world.season, "NVDA", day("02-05"), "ok", world.splits, unit)
    # Once the split has happened there is one unit left, and nothing to state.
    world.evening("02-10")
    world.keep(release(world.season, "NVDA", day("02-10"), "ok", world.splits))
    world.evening("02-12")
    assert world.season.frozen == {} and world.worth("yolo") == near(9998)


def test_a_release_by_a_caller_that_forgot_the_split_freezes_again_and_loses_nothing(both_units):
    from v2.duel.engine import release

    world = both_units
    world.keep(release(world.season, "NVDA", day("02-05"), "ok"))
    world.evening("02-10")
    assert set(world.season.frozen) == {"NVDA"}
    assert world.worth("yolo") == near(9998) and len(world.fills("yolo")) == 1


def test_a_stated_unit_settles_a_doubt_and_never_contradicts_clear_prices(both_units):
    """The supplier put its file back in one unit after the check."""
    from v2.duel.engine import release

    world = both_units
    world.keep(release(world.season, "NVDA", day("02-05"), "ok", world.splits, "already divided"))
    world.level("NVDA", "02-04", 100.0)
    world.evening("02-08")
    assert world.season.closes["NVDA"] == near(100) and world.season.frozen == {}

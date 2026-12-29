"""A company gives its shareholders a part of itself: whoever held it is paid in cash.

YOLO holds 40 NVIDIA bought at 100, protected at 70, cash 5998: a book of 9998. On
Thursday 4 February NVIDIA parts with a company worth 65 a share, and opens at 35.
Prices are flat otherwise, so every number is worked out by hand.
"""

import json
import re
import shlex
from pathlib import Path

import pytest

from tests.v2.helpers import World, buy, day, move, sell
from v2 import frozen
from v2.duel.engine import CAPITAL, LIMIT_CRYPTO, LIMIT_STOCK, LedgerError, freeze, release, spin_off
from v2.duel.ledger import append, dump, load, parse, replay

near = pytest.approx
THURSDAY, FRIDAY = day("02-04"), day("02-05")
WHY = "65 a share: closing price of the new company, from the exchange's site"


@pytest.fixture
def world():
    w = World()
    w.play("yolo", "02-01", buy("NVDA", 4000, 70))
    w.evening("02-03")
    w.level("NVDA", "02-04", 35)
    return w


def freed(world):
    """Friday evening, the name released at its new price: 5998 + 40 x 35 = 7398."""
    world.evening("02-05")
    world.keep(release(world.season, "NVDA", FRIDAY, "real", checked=(FRIDAY, 35.0)))
    return world


def credit(world, amount=65.0, on=THURSDAY):
    return world.keep(spin_off(world.season, "NVDA", on, amount, WHY))


def test_the_credit_and_the_fall_leave_the_book_where_it_was(world):
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"} and world.worth("yolo") == near(9998)
    freed(world)
    assert world.worth("yolo") == near(5998 + 1400)
    new = credit(world)
    assert world.book("yolo").cash == near(5998 + 40 * 65) and world.worth("yolo") == near(9998)
    # No fee, and the record says whom, how much, why, and since when it counts.
    assert new == [{
        "kind": "spin-off", "day": "2027-02-04", "ticker": "NVDA", "amount": 65.0, "why": WHY,
        "shares": {"yolo": near(40)}, "credits": {"yolo": near(2600)},
        "after": "2027-02-05 stocks", "counts": "on the next day settled",
    }]


def test_the_part_that_left_is_never_counted_twice_while_the_name_is_frozen(world):
    """At its old price the name still holds that part: 9998 + 2600 on a Friday."""
    world.evening("02-05")
    with pytest.raises(ValueError, match="release it first"):
        credit(world)
    freed(world)
    # Frozen again for another reason, its last sound price is from after that day.
    world.keep(freeze(world.season, "NVDA", day("02-08"), "odd"))
    credit(world)
    assert world.worth("yolo") == near(9998)


def test_whoever_held_it_at_the_opening_is_paid_even_if_it_was_sold_since(world):
    world.level("NVDA", "02-04", 72)  # no freeze: 28 a share
    world.play("yolo", "02-03", sell("NVDA"))
    world.play("sharp", "02-03", buy("AAPL", 1000, 90))
    world.play("frenchie", "02-03", buy("NVDA", 1000, 70))  # bought that morning: not entitled
    world.evening("02-05")
    assert "NVDA" not in world.book("yolo").positions and "NVDA" in world.book("frenchie").positions
    new = credit(world, 28.0)
    assert new[0]["credits"] == {"yolo": near(1120)}
    # 5998, sold at 72 for 2880 less 1.44 of fee, and 1120.
    assert world.worth("yolo") == near(5998 + 2880 - 1.44 + 1120)


def test_a_holder_whose_protective_sale_the_fall_sets_off_is_paid_too(world):
    world.level("NVDA", "02-04", 72)
    world.play("yolo", "02-03", move("NVDA", 72.5))
    world.evening("02-05")
    assert world.fills("yolo")[-1][4] == "protective-opening"
    assert credit(world, 28.0)[0]["credits"] == {"yolo": near(1120)}


def test_a_machine_is_paid_like_everyone():
    from tests.v2.test_engine_by_hand import machines
    world = World()
    world.evening("02-01")
    machines(world, "02-01")
    world.evening("02-05")
    new = world.keep(spin_off(world.season, "NEM", THURSDAY, 10.0, WHY))
    assert new[0]["credits"] == {"equal-parts": near(9950 / 5 / 100 * 10)}


def test_a_purchase_decided_at_midnight_is_held_at_the_next_opening():
    """Wednesday, 3000 of NVIDIA at 95 waits for the bitcoin that midnight sells."""
    world = World()
    world.play("frenchie", "02-01", buy("BTC-USD", 4000, 90), buy("ETH-USD", 4000, 75),
               buy("NVDA", 3000, 70, limit=95))
    world.price("NVDA", "02-03", low=95)
    world.price("BTC-USD", "02-03", open=85)
    world.evening("02-03")
    assert "NVDA" not in world.book("frenchie").positions
    world.level("NVDA", "02-04", 72)
    world.midnight("02-04")
    assert credit(world, 28.0)[0]["shares"] == {"frenchie": near(3000 / 95)}


def test_it_is_never_counted_twice(world, tmp_path):
    freed(world)
    ledger = tmp_path / "ledger.jsonl"
    append(ledger, world.events)
    first = spin_off(world.season, "NVDA", THURSDAY, 65.0, WHY)[1]
    append(ledger, first)
    before = ledger.read_text()
    for again in (first, spin_off(world.season, "NVDA", THURSDAY, 60.0, WHY)[1]):
        with pytest.raises(LedgerError, match="twice"):
            append(ledger, again)
    assert ledger.read_text() == before


def test_replaying_the_record_gives_the_same_books_and_checks_the_credit(world):
    freed(world)
    credit(world)
    world.evening("02-12")
    assert replay(parse(dump(world.events))) == world.season
    for field, wrong in (("credits", {"yolo": 2700.0}), ("shares", {"yolo": 41.0}), ("credits", {"eddie": 2600.0})):
        changed = [{**e, field: wrong} if e["kind"] == "spin-off" else e for e in world.events]
        with pytest.raises(LedgerError, match="spin-off"):
            replay(changed)


def test_a_published_week_does_not_change_and_the_next_one_has_the_credit(world):
    world.level("NVDA", "02-04", 72)
    world.evening("02-05")
    week_1 = dict(world.season.scores[0])
    credit(world, 28.0)
    world.evening("02-12")
    assert world.season.scores[0] == week_1 and week_1["values"]["yolo"] == near(5998 + 2880)
    assert world.season.scores[1]["values"]["yolo"] == near(9998)
    assert week_1["values"]["yolo"] < CAPITAL


def test_the_amount_is_for_the_shares_of_that_day(world):
    """Two for one on Monday 8, after the spin-off: still 40 shares at 28."""
    world.level("NVDA", "02-04", 72)
    world.splits[day("02-08")] = {"NVDA": 2.0}
    world.level("NVDA", "02-08", 36)
    world.evening("02-10")
    assert world.book("yolo").positions["NVDA"].shares == near(80)
    assert credit(world, 28.0)[0]["credits"] == {"yolo": near(1120)}


@pytest.mark.parametrize("split_day", ["02-04", "late", "late, that day"])
def test_a_split_that_day_or_found_late_is_in_the_shares(world, split_day):
    """Ten for one that morning, or the day before and found after: 400 shares."""
    if split_day == "02-04":
        world.level("NVDA", "02-04", 7.2)
        world.splits[THURSDAY] = {"NVDA": 10.0}
        world.evening("02-05")
    else:
        world = World()
        world.play("yolo", "02-01", buy("NVDA", 4000, 70))
        world.midnight("02-02")
        world.keep(freeze(world.season, "NVDA", day("02-03"), "odd"))
        world.evening("02-05")
        world.splits[THURSDAY if "that day" in split_day else day("02-03")] = {"NVDA": 10.0}
        world.keep(release(world.season, "NVDA", FRIDAY, "a split", world.splits, checked=(FRIDAY, 10.0)))
    assert credit(world, 2.8)[0]["shares"] == {"yolo": near(400)}


def test_the_credit_can_buy_from_the_next_day_and_not_before(world):
    """Typed after Wednesday's close: Wednesday's own midnight is already past."""
    world.level("NVDA", "02-04", 72)
    world.play("yolo", "02-08")
    world.evening("02-10")
    night = world.book("yolo").night_cash
    credit(world, 28.0)
    assert world.book("yolo").night_cash == night
    world.midnight("02-10")
    assert world.book("yolo").night_cash == near(5998 + 1120)
    other = World()
    other.play("yolo", "02-01", buy("NVDA", 4000, 70))
    other.midnight("02-04")
    credit(other, 28.0)
    assert other.book("yolo").night_cash == other.book("yolo").cash == near(5998 + 1120)


@pytest.mark.parametrize(("on", "amount", "reason"), [
    ("02-08", 65, "not settled"), ("02-06", 65, "closed"), ("02-02", 65, "nobody"),
    ("01-31", 65, "closed"), ("02-04", 0, "amount"), ("02-04", float("nan"), "amount"), ("02-04", -3, "amount"),
])
def test_what_cannot_be_credited_is_refused(world, on, amount, reason):
    world.evening("02-05")
    with pytest.raises(ValueError, match=reason):
        spin_off(world.season, "NVDA", day(on), amount, WHY)


def test_after_the_last_day_there_is_no_day_left_to_count_it(world):
    world.level("NVDA", "02-04", 72)
    world.evening("04-09")
    with pytest.raises(ValueError, match="over"):
        spin_off(world.season, "NVDA", THURSDAY, 28.0, WHY)


# --- the program --------------------------------------------------------------------


@pytest.fixture
def desk(world, tmp_path):
    freed(world)
    ledger = tmp_path / "data/season-2/ledger.jsonl"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(dump(world.events))
    (tmp_path / "splits.json").write_text("{}")

    def run(*args):
        return frozen.main(["--data", str(tmp_path / "data"), "--store", str(tmp_path),
                            "--splits", str(tmp_path / "splits.json"), "spin-off", "NVDA", *args])

    run.ledger, run.splits = ledger, tmp_path / "splits.json"
    return run


LOOK = ("--day", "2027-02-04", "--amount", "65")


def test_a_look_shows_who_gets_what_then_the_command_saves_it(desk, capsys):
    before = desk.ledger.read_text()
    assert desk(*LOOK) == 1 and desk.ledger.read_text() == before
    said = capsys.readouterr().out
    assert "YOLO Sapiens: 40 shares x 65 = 2,600; book 7,398 -> 9,998" in said
    assert "Nothing is saved" in said and "next day settled" in said
    typed = shlex.split(re.search(r"spin-off NVDA (.*)$", said, re.M)[1])
    assert typed[-4:-2] == ["--total", "2600"]
    assert desk(*typed) == 0
    line = json.loads(desk.ledger.read_text().removeprefix(before))
    assert line["credits"] == {"yolo": near(2600)} and load(desk.ledger).books["yolo"].cash == near(8598)
    assert desk(*typed) == 1  # twice
    assert "already" in capsys.readouterr().out


def test_a_look_lists_the_credits_already_paid_for_that_name(desk, capsys):
    # The same spin-off typed under the next day is another date, so it is not refused.
    look = LOOK
    desk(*look)
    assert "Already credited" not in capsys.readouterr().out
    desk(*look, "--total", "2600", "--why", "a source")
    capsys.readouterr()
    desk("--day", "2027-02-05", "--amount", "65")
    assert f"Already credited for NVDA: 65 dollars a share on {THURSDAY}." in capsys.readouterr().out


@pytest.mark.parametrize(("args", "reason"), [
    ((*LOOK, "--total", "2500", "--why", "x"), "2600, not 2500"),
    ((*LOOK, "--total", "nan", "--why", "x"), "2600, not nan"),
    ((*LOOK, "--total", "2600"), "--why"),
    (("--day", "2027-02-08", "--amount", "65"), "not settled"),
    (("--day", "2027-02-04", "--amount", "0"), "amount"),
])
def test_a_number_that_does_not_agree_saves_nothing(desk, capsys, args, reason):
    before = desk.ledger.read_text()
    assert desk(*args) == 1
    assert reason in capsys.readouterr().out and desk.ledger.read_text() == before


def test_the_command_also_waits_for_the_release(desk, world, capsys):
    kept = [e for e in world.events if e["kind"] != "release"]
    desk.ledger.write_text(dump(kept))
    assert desk(*LOOK) == 1 and "release it first" in capsys.readouterr().out
    assert desk.ledger.read_text() == dump(kept)
    frozen.main(["--data", str(desk.ledger.parents[1]), "--store", str(desk.splits.parent),
                 "--splits", str(desk.splits), "release", "NVDA"])
    assert "then credit them" in capsys.readouterr().out


# --- the rules ----------------------------------------------------------------------


def test_the_rules_say_so():
    text = re.sub(r"\s+", " ", (Path(frozen.__file__).parent / "RULES.md").read_text("utf-8"))
    assert f"at least {LIMIT_STOCK:g} times" in text and f"the limit is {LIMIT_CRYPTO:g} times" in text
    for said in ("A real move of that size freezes", "its protective sale waits",
                 "held the name at that day's opening", "There is no fee",
                 "A week already published does not change", "dividends are not counted"):
        assert said in text

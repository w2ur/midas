"""A missing or odd price freezes one name, says so, and a person lets it go.

Prices are 100 dollars except where a test changes them, so every expected number is
worked out by hand beside it. The usual start: YOLO buys 4,000 dollars of NVIDIA on
Tuesday 2 February, 40 shares for a fee of 2, protected at 90. Cash 5998, book 9998.
"""

import json
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.v2.helpers import World, buy, day, evening
from v2 import frozen
from v2.duel.cast import UNIVERSE, is_crypto
from v2.duel.engine import (
    LedgerError,
    freeze,
    momentum_3,
    release,
    run_machines,
    settle,
    value,
)
from v2.duel.ledger import append, dump, load, parse, replay
from v2.duel.prices import Prices, known_splits

near = pytest.approx


@pytest.fixture
def world():
    w = World()
    w.play("yolo", "02-01", buy("NVDA", 4000, 90))
    w.play("yolo", "02-03", buy("AMD", 1000, 90))
    return w


# --- what freezes a name, and what does not ----------------------------------------


@pytest.mark.parametrize(("ticker", "price", "is_frozen"), [
    ("NVDA", 139.9, False), ("NVDA", 140, True),  # 1.4 times
    ("NVDA", 71.5, False), ("NVDA", 71.4, True),  # 1 / 1.4 = 0.71429
    ("NVDA", 66.67, True), ("NVDA", 50, True),  # splits of 3 for 2, of 2 for 1
    ("BTC-USD", 199, False), ("BTC-USD", 200, True),
    ("BTC-USD", 50.1, False), ("BTC-USD", 50, True),
])
def test_the_distance_from_which_a_price_looks_wrong(world, ticker, price, is_frozen):
    world.level(ticker, "02-04", price)
    world.evening("02-05")
    assert set(world.season.frozen) == ({ticker} if is_frozen else set())


def test_an_odd_price_freezes_that_name_alone_and_moves_no_money(world):
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"}
    why = next(e["why"] for e in world.events if e["kind"] == "freeze")
    assert why == "open 12.5 is 0.125 times the last sound close, 100"
    assert [f[2] for f in world.fills("yolo")] == ["NVDA", "AMD"]  # AMD was bought that day
    assert world.worth("yolo") == near(9998 - 1)


@pytest.mark.parametrize("wrong", [dict(low=50), dict(high=150)])
def test_one_false_extreme_is_enough(world, wrong):
    """A lowest price of 50 that never was would have sold the holding at 90."""
    world.price("NVDA", "02-04", open=100, close=100, **wrong)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"} and len(world.fills("yolo")) == 2


def test_the_first_day_is_compared_with_the_supplier_s_own_day_before():
    world = World()
    world.level("NVDA", "02-01", 1000)
    world.evening("02-01")
    assert set(world.season.frozen) == {"NVDA"}


@pytest.mark.parametrize(("bar", "sold"), [
    # Opens at 89.6, under a lowest price of 90.2: a price of the day all the same.
    (dict(open=89.6, high=95, low=90.2, close=94), 89.6),
    # Closes at 89.8, under a lowest price of 90.2: 90 was reached.
    (dict(open=95, high=96, low=90.2, close=89.8), 90),
])
def test_a_supplier_s_small_disagreement_with_itself_is_not_a_wrong_price(world, bar, sold):
    world.changed["NVDA", day("02-04")] = bar
    world.evening("02-05")
    sale = next(f for f in world.fills("yolo") if f[1] == "SELL")
    assert world.season.frozen == {} and sale[3] == sold


def test_a_larger_disagreement_is(world):
    world.changed["NVDA", day("02-04")] = dict(open=96, high=99, low=97.1, close=98)  # 1.1%
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"}


# --- release ------------------------------------------------------------------------


def test_a_release_with_the_checked_price_makes_the_loss_real(world):
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    friday = day("02-05")
    world.keep(release(world.season, "NVDA", friday, "checked", checked=(friday, 12.5)))
    # Cash 5998 - 1001 = 4997, 40 shares at 12.5, 1000 dollars of AMD.
    assert world.worth("yolo") == near(4997 + 500 + 1000)
    world.evening("02-08")
    # Monday opens under 90: sold at 12.5, for 500 dollars less 1 of fee.
    assert world.fills("yolo")[-1] == ("02-08", "SELL", "NVDA", 12.5, "protective-opening")
    assert world.book("yolo").cash == near(4997 + 499)


def test_a_release_without_the_price_freezes_again_at_the_next_one(world):
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    world.keep(release(world.season, "NVDA", day("02-05"), "checked"))
    world.evening("02-08")
    assert set(world.season.frozen) == {"NVDA"} and world.worth("yolo") == near(9997)


def test_a_release_is_not_a_pass_for_the_next_wrong_price(world):
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    friday = day("02-05")
    world.keep(release(world.season, "NVDA", friday, "checked", checked=(friday, 12.5)))
    world.level("NVDA", "02-08", 1250)
    world.evening("02-08")
    assert set(world.season.frozen) == {"NVDA"} and len(world.fills("yolo")) == 2


@pytest.mark.parametrize("checked", [("02-05", 0), ("02-05", float("nan")), ("02-08", 12.5)])
def test_a_release_needs_a_real_price_of_a_day_already_past(world, checked):
    world.keep(freeze(world.season, "NVDA", day("02-05"), "odd"))
    on, price = checked
    with pytest.raises(ValueError, match="not a checked price"):
        release(world.season, "NVDA", day("02-05"), "ok", checked=(day(on), price))


# --- a share split ------------------------------------------------------------------


def test_a_split_nobody_announced_is_frozen_then_counted_once(world):
    """Ten shares for one on Thursday 4: the price falls from 100 to 10."""
    world.level("NVDA", "02-04", 10)
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"} and world.worth("yolo") == near(9997)
    world.splits[day("02-04")] = {"NVDA": 10.0}
    friday = day("02-05")
    world.keep(release(world.season, "NVDA", friday, "a split", world.splits, checked=(friday, 10.0)))
    held = world.book("yolo").positions["NVDA"]
    assert (held.shares, held.cost, held.stop) == (near(400), near(10), near(9))
    world.evening("02-12")
    assert world.season.frozen == {} and world.worth("yolo") == near(9997)
    assert len(world.fills("yolo")) == 2
    assert replay(parse(dump(world.events))) == world.season


def test_a_split_announced_needs_nobody(world):
    world.splits[day("02-04")] = {"NVDA": 10.0}
    world.level("NVDA", "02-04", 10)
    world.evening("02-12")
    assert world.season.frozen == {} and world.worth("yolo") == near(9997)


def test_a_split_announced_that_did_not_happen_freezes(world):
    world.splits[day("02-04")] = {"NVDA": 10.0}  # and the price stays at 100
    world.evening("02-05")
    assert set(world.season.frozen) == {"NVDA"} and world.worth("yolo") == near(9997)


def test_a_split_is_never_counted_twice(world):
    world.splits[day("02-04")] = {"NVDA": 10.0}
    world.level("NVDA", "02-04", 10)
    world.evening("02-05")
    split = next(e for e in world.events if e["kind"] == "split")
    with pytest.raises(LedgerError, match="counted twice"):
        replay([*world.events, split])


# --- the supplier's files -----------------------------------------------------------


def store(folder, world, last):
    """The world's prices as the supplier's files, from 1 January."""
    folder.mkdir(exist_ok=True)
    first = day("01-01")
    for t in UNIVERSE:
        rows = []
        for n in range((day(last) - first).days + 1):
            d = first + timedelta(days=n)
            if (d.weekday() < 5 or is_crypto(t)) and (bar := world.bars(t, d)):
                rows.append(json.dumps({"date": str(d), **bar, "adj_close": 1.0}))
        (folder / f"{t}.jsonl").write_text("\n".join(rows) + "\n")
    return folder


def test_twenty_one_days_are_twenty_one_days_even_when_the_file_skips_some(tmp_path):
    world = World()
    for d in ("01-12", "01-13", "01-14"):
        world.missing("NVDA", d)
    world.level("NVDA", "01-05", 200)
    closes = Prices(store(tmp_path, world, "02-02")).history("NVDA", day("02-02"))
    # 1 and 4 January at 100, then 21 weekdays from the 5th to 2 February at 200.
    assert closes == [100, 100] + [200] * 21
    # 21 trading days before 2 February is 4 January: the rise is seen.
    assert closes[-1] / closes[-22] == 2


def test_a_cryptocurrency_s_average_covers_every_day(tmp_path):
    world = World()
    world.missing("BTC-USD", "01-10")
    prices = Prices(store(tmp_path, world, "02-02"))
    assert prices.history("BTC-USD", day("02-02")) == [100] * 33  # 31 days and 2


def test_only_the_close_is_read_never_the_one_with_dividends(tmp_path):
    prices = Prices(store(tmp_path, World(), "02-02"))  # every adj_close is 1
    assert set(prices.history("KO", day("02-02"))) == {100}


@pytest.mark.parametrize("since", ["01-01", "02-01", "02-04", "02-08"])
def test_momentum_is_not_fooled_by_a_file_in_two_units(tmp_path, since):
    """Ten for one on Thursday 4. The file changes unit that day, before or after, or
    is divided from the start. NVIDIA rose from 80 to 100, everything else is flat."""
    world = World()
    world.level("NVDA", "01-01", 80)
    world.level("NVDA", "01-20", 100)
    divided = lambda t, d: (  # noqa: E731
        {k: v / 10 for k, v in world.bars(t, d).items()}
        if t == "NVDA" and d >= day(since) and world.bars(t, d) else world.bars(t, d))
    copy = World()
    copy.bars = divided
    prices = Prices(store(tmp_path, copy, "02-10"), {day("02-04"): {"NVDA": 10.0}})
    closes = {t: prices.history(t, day("02-10")) for t in UNIVERSE if not is_crypto(t)}
    assert closes["NVDA"][-22] == near(8) and closes["NVDA"][-1] == near(10)
    assert momentum_3(closes)[0] == "NVDA"


def test_a_real_fall_near_a_split_is_not_taken_for_it(tmp_path):
    world = World()
    world.level("NVDA", "02-05", 80)
    prices = Prices(store(tmp_path, world, "02-10"), {day("02-04"): {"NVDA": 2.0}})
    assert set(prices.history("NVDA", day("02-10"))) == {100, 80}


def test_every_name_has_the_prices_the_machines_need():
    """On the real files: a name the supplier does not know would show here."""
    prices = Prices()
    newest = {c: max(max(prices._rows(t)) for t in UNIVERSE if is_crypto(t) == c) for c in (True, False)}
    for t in UNIVERSE:
        needs = 200 if t == "BTC-USD" else 22
        last = max(prices._rows(t))
        behind = date.fromisoformat(newest[is_crypto(t)]) - date.fromisoformat(last)
        assert behind <= timedelta(days=7), f"{t} stopped on {last}"
        assert len(prices.history(t, day("12-31").replace(year=2026))) >= needs, t


@pytest.mark.parametrize("text", [
    '{"2027-02-10": {"NVIDIA": 10}}', '{"2027-02-10": {"NVDA": 1}}', '{"2027-02-10": {"NVDA": 0}}',
    '{"2027-02-10": {"NVDA": "10"}}', '{"10 February": {"NVDA": 10}}', '{"2027-02-10": {"BTC-USD": 2}}',
    '{"2027-02-10": {"NVDA": true}}', "{",
])
def test_a_splits_file_with_a_mistake_is_an_error_not_no_split(tmp_path, text):
    (tmp_path / "splits.json").write_text(text)
    with pytest.raises(ValueError):
        known_splits(tmp_path / "splits.json")


def test_the_splits_file_of_the_repository_is_readable():
    assert isinstance(known_splits(), dict)


# --- the program William uses, from the alert to the release -------------------------


@pytest.fixture
def desk(world, tmp_path):
    """NVIDIA falls to 12.5 on Thursday 4; everything is saved on Friday evening."""
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    ledger = tmp_path / "data" / "season-2" / "ledger.jsonl"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(dump(world.events))
    splits = tmp_path / "splits.json"
    splits.write_text("{}")
    store(tmp_path / "store", world, "02-05")

    def run(*args):
        return frozen.main([
            "--data", str(tmp_path / "data"), "--store", str(tmp_path / "store"),
            "--splits", str(splits), *args,
        ])

    run.ledger, run.splits, run.folder = ledger, splits, tmp_path
    return run


LET_GO = ("release", "NVDA", "--price", "12.5", "--why", "read on the exchange's site")


def test_the_alert_says_what_who_and_what_to_type(desk, capsys):
    assert desk() == 1
    said = capsys.readouterr().out
    for part in (
        "NVIDIA (`NVDA`)", "frozen since 2027-02-04", "0.125 times", "100 on 2027-02-03",
        "12.5 for 2027-02-05", "YOLO Sapiens", "release NVDA --price 12.5",
    ):
        assert part in said
    assert said.count("- **") == 1


def test_the_release_is_saved_with_its_reason_and_ends_the_alert(desk, capsys):
    before = desk.ledger.read_text()
    assert desk(*LET_GO, "--unit", "real move") == 0
    added = desk.ledger.read_text().removeprefix(before)
    assert json.loads(added) == {
        "kind": "release", "day": "2027-02-05", "ticker": "NVDA", "unit": "real move",
        "why": "read on the exchange's site", "price": 12.5, "priced": "2027-02-05",
    }
    assert load(desk.ledger).closes["NVDA"] == 12.5
    capsys.readouterr()
    assert desk() == 0 and "no price is frozen" in capsys.readouterr().out


@pytest.mark.parametrize(("args", "reason"), [
    (("release", "AMD", "--price", "100", "--why", "x"), "not frozen"),
    (("release", "NVDA", "--why", "x"), "check it"),
    (("release", "NVDA", "--price", "100", "--why", "x"), "still wrong"),
    (("release", "NVDA", "--price", "12.7", "--why", "x"), "still wrong"),  # 1.6% away
    (("release", "NVDA", "--price", "nan", "--why", "x"), "still wrong"),
    (("release", "NVDA", "--price", "12.5", "--why", " "), "how the price was checked"),
    (LET_GO, "was 100 and is now 12.5"),  # a split, or a fall? it must be said
    ((*LET_GO, "--unit", "already divided"), "no split"),
])
def test_a_release_that_would_be_a_mistake_is_refused_and_saves_nothing(desk, capsys, args, reason):
    before = desk.ledger.read_text()
    assert desk(*args) == 1
    assert reason in capsys.readouterr().out and desk.ledger.read_text() == before


def test_a_dry_run_saves_nothing(desk):
    before = desk.ledger.read_text()
    assert desk(*LET_GO, "--unit", "real move", "--dry-run") == 0
    assert desk.ledger.read_text() == before


def test_a_split_written_in_the_file_is_counted_at_the_release(desk, capsys):
    """Eight for one: 40 shares at 100 become 320 at 12.5, worth 4,000 as before."""
    desk.splits.write_text('{"2027-02-04": {"NVDA": 8}}')
    assert desk(*LET_GO) == 0
    assert "8 new shares for one" in capsys.readouterr().out
    held = load(desk.ledger).books["yolo"].positions["NVDA"]
    assert (held.shares, held.stop) == (near(320), near(11.25))


def test_a_split_still_to_come_already_in_the_price(desk):
    desk.splits.write_text('{"2027-02-10": {"NVDA": 8}}')
    assert desk(*LET_GO) == 1
    assert desk(*LET_GO, "--unit", "already divided") == 0
    season = load(desk.ledger)
    assert season.closes["NVDA"] == 100 and season.books["yolo"].positions["NVDA"].shares == 40


def test_a_price_still_missing_can_be_released_without_one(desk, world):
    world.missing("AMD", "02-08")
    world.evening("02-08")
    desk.ledger.write_text(dump(world.events))
    store(desk.folder / "store", world, "02-08")
    assert desk("release", "AMD", "--price", "100", "--why", "x") == 1
    assert desk("release", "AMD", "--why", "the supplier was down") == 0


def test_what_cannot_be_read_is_never_healthy(desk, capsys):
    desk.splits.write_text("{")
    assert desk() == 2
    desk.splits.write_text("{}")
    desk.ledger.write_text(desk.ledger.read_text() + "{\n")
    assert desk() == 2


def test_only_the_season_being_played_can_raise_the_alert(desk, world, capsys):
    """A rehearsal left with a frozen name must not keep the alert on for ever."""
    later = World()
    later.evening("02-08")
    (desk.folder / "data" / "z-later").mkdir()
    (desk.folder / "data" / "a-empty").mkdir()
    (desk.folder / "data" / "a-empty" / "ledger.jsonl").write_text("")
    (desk.folder / "data" / "z-later" / "ledger.jsonl").write_text(dump(later.events))
    assert desk() == 0
    world.evening("04-09")  # the end of the season ends the alert too
    assert world.season.frozen
    desk.ledger.write_text(dump(world.events))
    assert desk() == 0


def test_nothing_published_yet_is_said_and_is_not_a_failure(tmp_path, capsys):
    assert frozen.main(["--data", str(tmp_path)]) == 0
    assert "nothing is published yet" in capsys.readouterr().out


def test_a_machine_goes_on_while_a_name_it_wants_is_frozen(world):
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-08")
    monday = day("02-08")
    rise = lambda t, d: [100.0] * 21 + [130.0 if t in ("NVDA", "AMD", "MU") else 100.0]  # noqa: E731
    season, _ = run_machines(world.season, world.cal, monday, evening(monday), rise)
    world.season = season
    world.evening("02-10")
    # Two thirds of 9950 invested, the frozen third in cash.
    book = world.book("momentum-3")
    assert set(book.positions) == {"AMD", "MU"}
    assert book.cash == near(10000 - 2 * (9950 / 3) * 1.0005)


# --- the review of 29 December --------------------------------------------------------
# Regression: 2ced070ef, for every test below.


@pytest.fixture
def missing(tmp_path):
    """NVIDIA has no price on Thursday 4, and is back at 100 on Friday 5: frozen."""
    world = World()
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.missing("NVDA", "02-04")

    def run(splits, *args):
        world.splits = {day(d): s for d, s in splits.items()} if run.announced else {}
        world.evening("02-05")
        ledger = tmp_path / "data" / "season-2" / "ledger.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        if not ledger.exists() or run.announced:
            ledger.write_text(dump(world.events))
        store(tmp_path / "store", world, "02-05")
        (tmp_path / "splits.json").write_text(json.dumps({f"2027-{d}": s for d, s in splits.items()}))
        code = frozen.main([
            "--data", str(tmp_path / "data"), "--store", str(tmp_path / "store"),
            "--splits", str(tmp_path / "splits.json"), "release", "NVDA", *args, "--why", "checked"])
        season = load(ledger)
        return code, value(season.books["yolo"], season.closes)

    run.announced, run.world = False, world
    return run


def test_a_price_that_has_not_moved_is_never_taken_for_a_divided_one(missing, capsys):
    """Book 5998 + 40 x 100 = 9998. Counting 100 as a price divided by 8 gave 37,998."""
    ahead = {"02-10": {"NVDA": 8}}
    assert missing(ahead, "--price", "100", "--unit", "already divided") == (1, near(9998))
    assert "not been divided" in capsys.readouterr().out
    assert missing(ahead, "--price", "100") == (0, near(9998))  # and no unit is asked for


def test_a_split_typed_on_a_day_it_did_not_happen_multiplies_nothing(missing, capsys):
    """Ten for one written for Thursday, and the price still 100: it gave 45,998."""
    wrong = {"02-04": {"NVDA": 10}}
    assert missing(wrong, "--price", "100", "--unit", "real move") == (1, near(9998))
    assert "did not happen" in capsys.readouterr().out
    assert missing({}, "--price", "100") == (0, near(9998))


def test_a_split_already_counted_that_did_not_happen_is_cancelled_by_its_inverse(missing, capsys):
    missing.announced = True
    wrong = {"02-04": {"NVDA": 10}}
    # Counted on Thursday, while frozen: 400 shares at 10. Then the price is still 100.
    assert missing(wrong, "--price", "100", "--unit", "real move") == (1, near(9998))
    assert '"2027-02-05": {"NVDA": 0.1}' in capsys.readouterr().out
    missing.announced = False
    assert missing({**wrong, "02-05": {"NVDA": 0.1}}, "--price", "100") == (0, near(9998))


def test_a_missing_price_is_released_without_a_unit_even_with_a_split_ahead(missing):
    missing.world.missing("NVDA", "02-05")
    assert missing({"02-10": {"NVDA": 8}}) == (0, near(9998))


@pytest.mark.parametrize("text", [
    '{"2027-02-10": {"NVDA": 10}, "2027-02-10": {"KO": 2}}',  # the second hid the first
    '{"2027-02-10": {"NVDA": 10, "NVDA": 2}}',
    '{"2027-02-15": {"NVDA": 10}}', '{"2027-02-13": {"NVDA": 10}}',  # holiday, Saturday
])
def test_a_split_that_would_be_lost_in_silence_is_an_error(tmp_path, text):
    (tmp_path / "splits.json").write_text(text)
    with pytest.raises(ValueError):
        known_splits(tmp_path / "splits.json")


def test_the_engine_refuses_a_split_on_a_closed_day(world):
    world.splits[day("02-15")] = {"NVDA": 10.0}
    with pytest.raises(ValueError, match="closed"):
        world.evening("02-17")


@pytest.mark.parametrize("damage", [
    lambda text: text[:-20], lambda text: text.replace('"close": 100.0', '"close": "100.0"'),
    lambda text: "[]\n7\n" + text[:-20], lambda text: "\0" * 50,
])
def test_a_damaged_file_costs_its_own_name_only(tmp_path, damage):
    world = World()
    path = store(tmp_path, world, "02-01") / "KO.jsonl"
    path.write_text(damage(path.read_text()))
    prices = Prices(tmp_path)
    season, _ = settle(world.season, world.cal, prices.bar, evening(day("02-01")))
    assert set(season.frozen) == {"KO"}
    assert len(prices.history("NVDA", day("02-01"))) == 22


def test_a_file_that_is_not_text_costs_its_own_name_only(tmp_path):
    (store(tmp_path, World(), "02-01") / "KO.jsonl").write_bytes(b"\xff\xfe\n")
    prices = Prices(tmp_path)
    assert prices.bar("KO", day("02-01")) is None and prices.history("NVDA", day("02-01"))


@pytest.mark.parametrize("then", ["released", "frozen"])
def test_a_day_worked_out_before_a_freeze_or_a_release_is_not_saved_after(world, tmp_path, then):
    """Otherwise the name is neither frozen nor priced, and nobody is told."""
    ledger = tmp_path / "ledger.jsonl"
    if then == "released":
        world.keep(freeze(world.season, "NVDA", day("02-03"), "odd"))
    ledger.write_text(dump(world.events))
    _, stale = settle(world.season, world.cal, world.bars, evening(day("02-05")))
    change = (release(world.season, "NVDA", day("02-03"), "ok") if then == "released"
              else freeze(world.season, "NVDA", day("02-03"), "odd"))
    append(ledger, change[1])
    with pytest.raises(LedgerError, match="NVDA"):
        append(ledger, stale)
    world.season = load(ledger)
    append(ledger, settle(world.season, world.cal, world.bars, evening(day("02-05")))[1])


def test_the_command_printed_can_be_typed_on_the_owner_s_mac(desk, capsys):
    desk()
    said = capsys.readouterr().out
    command = re.search(r"`(git pull.*)`", said)[1]
    pull, run, add, push = command.split(" && ")
    assert pull == "git pull --ff-only" and push == "git push"
    assert run.startswith(".venv/bin/python v2/frozen.py release NVDA --price 12.5 ")
    assert add.startswith("git commit -m ") and add.endswith(" v2/data v2/splits.json")


def test_any_crash_is_could_not_run(desk, monkeypatch):
    monkeypatch.setattr(frozen, "report", lambda *a: 1 / 0)
    assert desk() == 2


def test_a_failing_import_is_could_not_run(tmp_path):
    shutil.copytree(Path(frozen.__file__).parent, tmp_path / "v2")
    (tmp_path / "v2/duel/prices.py").write_text("import nothing_of_that_name\n")
    done = subprocess.run([sys.executable, str(tmp_path / "v2/frozen.py")], capture_output=True)
    assert done.returncode == 2

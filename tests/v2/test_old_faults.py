"""The 46 faults of season 1, held against season 2: `v2/FAULTS.md`.

The faults are the rows of `docs/post-mortem/incidents.csv`. The first tests hold the
table to that file and to the tests it names. The others cover the faults nothing else
tested. `tests/v2/prove_faults.py` removes each protection in turn and checks that the
named test then fails.
"""

import ast
import csv
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.v2.helpers import World, buy, day, evening, move, sell
from tests.v2.prove_faults import PROOFS
from v2.duel.cast import UNIVERSE
from v2.duel.engine import SessionRefused, settle, submit
from v2.duel.ledger import dump

ROOT = Path(__file__).parents[2]
STATUSES = ("impossible", "tested", "watched", "to put in service")


@pytest.fixture
def world():
    return World()


def table():
    rows = re.findall(r"^\| `([\w-]+)` \|(.*)\|$", (ROOT / "v2/FAULTS.md").read_text("utf-8"), re.M)
    return {name: [cell.strip() for cell in rest.split("|")] for name, rest in rows}


def incidents():
    with (ROOT / "docs/post-mortem/incidents.csv").open(encoding="utf-8") as fh:
        return [r["id"] for r in csv.DictReader(fh) if r["kind"] == "incident"]


def test_the_table_holds_the_46_faults_and_no_other():
    names = incidents()
    assert len(names) == len(set(names)) == 46
    assert sorted(table()) == sorted(names)


def test_every_fault_has_one_status_and_the_totals_are_right():
    text = (ROOT / "v2/FAULTS.md").read_text("utf-8")
    given = [cells[1] for cells in table().values()]
    assert set(given) == set(STATUSES)
    for status in STATUSES:
        assert f"**{given.count(status)} {status}**" in text


def test_every_test_named_exists_and_every_tested_fault_has_its_proof():
    everywhere = "\n".join(p.read_text("utf-8") for p in (ROOT / "tests").rglob("test_*.py"))
    for name, (_, status, proof) in table().items():
        for test in re.findall(r"`(test_\w+)`", proof):
            assert f"def {test}(" in everywhere, (name, test)
        assert (name in PROOFS) == (status == "tested"), name
        for *_, test in PROOFS.get(name, []):
            assert f"`{test.split('::')[1]}`" in proof, name


# --- what makes a fault impossible -------------------------------------------------


def test_season_2_uses_nothing_of_season_1_and_the_engine_reads_no_file():
    """No currency, no converter, no news, no index and no watcher can come back."""
    for path in (ROOT / "v2").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            names = (
                [a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            )
            for root in {n.split(".")[0] for n in names}:
                assert root == "v2" or root in sys.stdlib_module_names, (path, root)
                if path.name == "engine.py":
                    assert root not in {"pathlib", "os", "io", "urllib", "subprocess"}


def test_every_name_is_priced_in_dollars():
    names = json.loads((ROOT / "data/tickers.json").read_text("utf-8"))
    assert {names[t]["currency"] for t in UNIVERSE} == {"USD"}


# --- faults that had no test yet ----------------------------------------------------


@pytest.mark.parametrize(("last_second", "key"), [
    # The New York close is 21:00 UTC in February and, from 14 March, 20:00.
    (datetime(2027, 2, 3, 20, 59, 59, tzinfo=UTC), "2027-02-02 all"),
    (datetime(2027, 3, 17, 19, 59, 59, tzinfo=UTC), "2027-03-16 all"),
    # Midnight, for the cryptocurrencies.
    (datetime(2027, 2, 3, 23, 59, 59, tzinfo=UTC), "2027-02-03 stocks"),
])
def test_a_day_still_trading_is_never_settled(world, last_second, key):
    world.until(last_second)
    assert world.season.settled.key == key
    world.until(last_second + timedelta(seconds=1))
    assert world.season.settled.key != key


def test_waiting_orders_are_checked_on_every_day_however_late_the_program_runs():
    """Nothing watches prices during the day: each day is looked at once complete. A
    program down for five days finds the same sales, at the same prices."""
    def story(times):
        world = World()
        world.price("KO", "02-04", open=100, low=90, close=99)
        world.price("NVDA", "02-08", open=99, low=94, close=99)
        world.price("BTC-USD", "02-06", open=99, low=88, close=99)
        world.play("frenchie", "02-03", buy("KO", 1000, 80, limit=95), buy("NVDA", 1000, 95),
                   buy("BTC-USD", 1000, 90))
        for t in times:
            world.until(t)
        return world

    end = evening(day("02-08"))
    late = story([end])
    hourly = story([evening(day("02-03")) + timedelta(hours=n) for n in range(121)])
    assert dump(late.events) == dump(hourly.events)
    assert late.fills("frenchie")[-3:] == [
        ("02-04", "BUY", "KO", 95, "waiting"),
        ("02-06", "SELL", "BTC-USD", 90, "protective"),
        ("02-08", "SELL", "NVDA", 95, "protective"),
    ]


def test_every_order_given_is_saved_or_refused_never_lost(world):
    """Season 1's Manager closed a position by setting its size to zero, and the order
    vanished with a warning nobody read."""
    world.play("yolo", "02-01", buy("NVDA", 1000, 90))
    given = [
        dict(action="BUY", ticker="NVDA", usd=0, stop=90), dict(action="CLOSE", ticker="NVDA"),
        sell("NVDA"), sell("NVDA"), move("AMD", 90), None, "sell", {},
    ]
    new = world.play("yolo", "02-03", *given)
    kept = [e for e in new if e["kind"] in ("order", "refuse")]
    assert len(kept) == len(given) and len({e["id"] for e in kept}) == len(given)
    assert [e["kind"] for e in kept].count("order") == 1
    assert all(e["reason"] for e in kept if e["kind"] == "refuse")


def test_a_session_at_dawn_keeps_the_date_of_the_evening_before(world):
    """22 July 2026: the session ran at 04:44 UTC and took the next day's name."""
    world.play("yolo", "02-03", at=datetime(2027, 2, 4, 4, 44, tzinfo=UTC))
    assert world.book("yolo").session == day("02-03")
    # At dawn on Friday, Friday's session is refused even if its prices were there.
    season, _ = settle(world.season, world.cal, world.bars, evening(day("02-05")))
    dawn = datetime(2027, 2, 5, 4, 44, tzinfo=UTC)
    with pytest.raises(SessionRefused, match="has not started"):
        submit(season, world.cal, "yolo", day("02-05"), dawn, {"orders": []})

"""What two independent reviews of 29 December 2026 found in the session program.

Regression: 13fe3f24d, for every test below.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from tests.v2.helpers import evening
from tests.v2.session_world import SEASON, Stage
from v2.duel import record
from v2.duel.calendar import SEASON_2
from v2.duel.cast import CHARACTERS, DUELS
from v2.duel.ledger import parse, replay
from v2.duel.origin import Offline
from v2.duel.play import advance

MONDAY, WEDNESDAY, FRIDAY = date(2027, 2, 1), date(2027, 2, 3), date(2027, 2, 5)
LAST = SEASON_2.end


@pytest.fixture
def stage(tmp_path):
    return Stage(tmp_path)


def events(stage, kind, account):
    return [e for e in parse(stage.ledger.decode()) if e["kind"] == kind and e.get("account") == account]


# --- A. silence is said -------------------------------------------------------------------------


def test_a_duel_character_without_a_post_is_asked_again_by_the_next_run(stage):
    stage.down.add("gold:post")
    assert stage.play() == "STOP: no post from Goldfinger"
    assert stage.github.main == {} and "post:gold" not in stage.github.work[-1]["answers"]
    stage.down.clear()
    assert stage.play(evening(MONDAY) + timedelta(hours=6)).startswith("DONE")
    assert all(p["status"] == "published" for p in stage.record(MONDAY)["posts"])


def test_posts_missing_until_the_last_try_are_a_failure_on_record(stage):
    stage.down |= {f"{c}:post" for c in CHARACTERS}
    assert [e.split(":")[0] for e in stage.night(MONDAY)] == ["STOP", "STOP", "DONE"]
    rec = stage.record(MONDAY)
    assert {p["status"] for p in rec["posts"]} == {"none"}
    said = " ".join(f["why"] for f in rec["failures"])
    assert "no post from YOLO Sapiens" in said and "no post from The Frenchie" in said


def test_translations_that_all_fail_are_a_failure_on_record(stage):
    stage.down.add("reader:translate")
    assert stage.play().startswith("DONE")
    assert stage.record(MONDAY)["failures"][-1]["why"] == "no translation was accepted"


# --- B. git fails for a moment --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["refresh", "progress", "publish"])
def test_a_moment_without_github_does_not_end_the_last_run(stage, name):
    real, left = getattr(stage.github, name), [3]

    def flaky(*args):
        if left[0]:
            left[0] -= 1
            raise Offline(f"git {name} failed")
        return real(*args)

    setattr(stage.github, name, flaky)
    assert stage.play(evening(MONDAY) + timedelta(hours=13)).startswith("DONE: the session of")
    assert left == [0] and len(events(stage, "session", "yolo")) == 1


@pytest.mark.parametrize("hours", [0, 15])
def test_no_github_at_all_ends_the_run_in_time(stage, hours):
    def down(*args):
        raise Offline("git push failed")

    stage.github.publish = down
    began = evening(MONDAY) + timedelta(hours=hours)
    assert stage.play(began, most=60) == "STOP: git push failed"
    assert stage.now - began <= timedelta(hours=1) and stage.now < SEASON_2.deadline(MONDAY)


# --- C. its own push ---------------------------------------------------------------------------------


class Cut(BaseException):
    pass


def test_killed_just_after_a_push_the_same_machine_goes_on(stage):
    def on_save(n, landed):
        if (n, landed) == (4, True):
            stage.github.on_save = lambda *_: None
            raise Cut

    stage.github.on_save = on_save
    with pytest.raises(Cut):
        stage.play()
    stage.machine -= 1  # the same scratch folder
    assert stage.play().startswith("DONE: the session of")


# --- D. the last session lost ------------------------------------------------------------------------


def test_the_last_session_lost_still_gives_a_final_score(stage):
    for s in SEASON_2.sessions[-3:-1]:
        stage.play(evening(s))
    asked = len(stage.asked)
    before = stage.ledger
    end = stage.play(datetime(2027, 4, 12, 21, 50, tzinfo=UTC))
    assert end == "DONE: the season is settled to its last day."
    assert stage.ledger.startswith(before) and len(stage.asked) == asked
    season = replay(parse(stage.ledger.decode()))
    assert (season.scores[-1]["day"], season.scores[-1]["week"]) == (str(LAST), 10)
    assert stage.record(LAST)["status"] == "missed"
    there = dict(stage.github.main)
    assert stage.play(datetime(2027, 4, 13, 3, 50, tzinfo=UTC)) == "DONE: no session is due."
    assert stage.github.main == there


def test_the_final_score_waits_for_its_prices(stage):
    stage.play(evening(SEASON_2.sessions[-2]))
    stage.late["stocks", LAST] = datetime(2027, 4, 13, tzinfo=UTC)
    assert stage.play(datetime(2027, 4, 12, 21, 50, tzinfo=UTC)).startswith("STOP: prices missing")
    assert stage.github.asked[-1][1] == "everything"
    assert stage.play(datetime(2027, 4, 13, 3, 50, tzinfo=UTC)).startswith("DONE: the season is settled")


def test_a_season_never_opened_is_not_settled(stage):
    assert stage.play(datetime(2027, 4, 12, 21, 50, tzinfo=UTC)) == "DONE: no session is due."
    assert stage.github.main == {}


def test_the_program_alone_ends_a_run_that_lost_its_own_files(stage):
    """A new machine has no scratch folder and still goes on from the work branch."""
    advance(stage.env())
    stage.machine = 9
    assert stage.play().startswith("DONE")
    assert set(stage.record(MONDAY)["characters"]) == set(CHARACTERS) >= set(DUELS)

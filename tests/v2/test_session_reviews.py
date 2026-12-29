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


# --- G, H, L. orders refused, and long ones -------------------------------------------------------------


def test_a_character_is_told_its_own_refusals_at_the_next_session(stage):
    stage.says["yolo:trade"] = {"orders": [
        {"action": "BUY", "ticker": "AIR.DE", "usd": "$900", "stop": 90, "why": "It flies."}]}
    stage.play()
    del stage.says["yolo:trade"]
    stage.play(evening(WEDNESDAY))
    text = stage.prompts["yolo", "trade"].split("since the last session\n")[1].split("\n\n")[0]
    assert "REFUSED: « action BUY ticker AIR.DE usd $900 stop 90 » (not on the list)" in text
    assert "REFUSED" not in stage.prompts["eddie", "trade"]


def test_refused_orders_are_shown_as_given(stage):
    given = {"action": "BUY", "ticker": "S&P 500", "usd": "1,200", "stop": "$90", "limit": None,
             "why": "1,200 dollars on everything."}
    stage.says["yolo:trade"] = {"orders": [given]}
    stage.play()
    assert events(stage, "refuse", "yolo")[0]["order"] == given


def test_no_text_of_a_model_is_saved_without_a_limit(stage):
    long = "word " * 20000
    stage.says["yolo:trade"] = {
        "orders": [{"action": "BUY", "ticker": "NVDA", "usd": 900, "stop": 90, "why": long},
                   {"action": long, "ticker": long, long: long}, long, *[{"action": "SELL"}] * 5000],
        "private_thought": long, "notebook": long}
    stage.says["yolo:post"] = {"text": long, "target": long, "ticker": long}
    stage.says["yolo:reply"] = {"text": long}
    good = stage._translate
    stage.says["translate"] = lambda p: {i: t + long for i, t in good("reader", p).items()}
    assert stage.play().startswith("DONE")
    assert len(stage.ledger) < 60_000
    assert max(len(json.dumps(e)) for e in events(stage, "refuse", "yolo")) < 1000
    rec = json.dumps(stage.record(MONDAY))
    assert len(rec) < 60_000 and "word word" not in rec
    assert stage.record(MONDAY)["characters"]["yolo"]["withheld"]
    assert events(stage, "order", "yolo")[0]["usd"] == 900


# --- I. two attacks on the same trade --------------------------------------------------------------------


@pytest.mark.parametrize("ways", [("$PG", "pg", "Procter & Gamble"), ("PG ", "Procter & Gamble (PG)", "$pg")])
def test_the_same_trade_under_three_spellings(stage, ways):
    for c, way in zip(("yolo", "satoshi", "gold"), ways, strict=True):
        stage.says[f"{c}:post"] = {"text": f"Soap again, says {c}.", "target": "Eddie", "ticker": way}
    stage.play()
    posts = {p["by"]: p for p in stage.record(MONDAY)["posts"] if p["kind"] == "post"}
    assert [posts[c]["status"] for c in ("yolo", "satoshi", "gold")] == ["published", "published", "removed"]


@pytest.mark.parametrize(("ordered", "ways"), [("BTC-USD", ("BTC", "$BTC", "Bitcoin")), ("AIR.DE", ("air.de",) * 3)])
def test_coins_and_refused_orders_count_as_trades_too(stage, ordered, ways):
    stage.says["satoshi:trade"] = {"orders": [
        {"action": "BUY", "ticker": ordered, "usd": 900, "stop": 90, "why": "Faith."}]}
    for c, way in zip(("yolo", "eddie", "gold"), ways, strict=True):
        stage.says[f"{c}:post"] = {"text": f"Faith again, says {c}.", "target": "Satoshi", "ticker": way}
    stage.play()
    posts = {p["by"]: p for p in stage.record(MONDAY)["posts"] if p["kind"] == "post"}
    assert [posts[c]["status"] for c in ("yolo", "eddie", "gold")] == ["published", "published", "removed"]


# --- K. what the checks refuse is said ---------------------------------------------------------------------


def test_the_characters_are_told_what_removes_their_text(stage):
    stage.play()
    for key in (("yolo", "trade"), ("frenchie", "post"), ("eddie", "reply")):
        assert "a figure that is not printed below removes your text" in stage.prompts[key]
    assert "words stay words and digits stay digits" in stage.prompts["reader", "translate"]


def test_true_small_counts_may_be_said(stage):
    """Ranks, holdings and orders are printed, so that a joke may count them."""
    stage.play()
    stage.says["yolo:post"] = {"text": "Eddie owns 1 name and gave 1 order. He is 4th.", "target": "Eddie"}
    stage.says["satoshi:post"] = {"text": "Eddie owns 13 names.", "target": "Eddie"}
    stage.play(evening(WEDNESDAY))
    posts = {p["by"]: p for p in stage.record(WEDNESDAY)["posts"] if p["kind"] == "post"}
    assert (posts["yolo"]["status"], posts["satoshi"]["status"]) == ("published", "removed")


# --- N. what happened to a holding, and the pace ---------------------------------------------------------------


def test_a_split_and_a_freeze_are_explained_to_their_holder_only(stage):
    stage.play()
    stage.world.splits[date(2027, 2, 3)] = {"PG": 4.0}
    stage.world.level("PG", "02-03", 25)
    stage.play(evening(WEDNESDAY))
    text = stage.prompts["eddie", "trade"]
    assert ("Procter & Gamble (PG) was split on Wednesday 3 February: each share became 4, "
            "worth that many times less. Nobody gained or lost anything") in text
    assert "was split" not in stage.prompts["satoshi", "trade"]
    stage.world.missing("PG", "02-04")
    stage.play(evening(FRIDAY))
    assert "Procter & Gamble (PG) was frozen on Thursday 4 February" in stage.prompts["eddie", "trade"]
    assert "was frozen" not in stage.prompts["satoshi", "trade"]


def test_a_release_and_a_spin_off_are_explained_to_their_holder(stage):
    from v2.duel.engine import release, spin_off
    from v2.duel.ledger import dump

    stage.play()
    stage.world.missing("PG", "02-03")
    stage.play(evening(WEDNESDAY))
    path = record.ledger_path(SEASON)
    season = replay(parse(stage.ledger.decode()))
    season, new = release(season, "PG", WEDNESDAY, "checked", checked=(WEDNESDAY, 90.0))
    season, more = spin_off(season, "PG", WEDNESDAY, 10.0, "checked")
    stage.github.main[path] += dump([*new, *more]).encode()
    stage.play(evening(FRIDAY))
    text = stage.prompts["eddie", "trade"]
    assert "Procter & Gamble (PG) was checked by a person and can be traded again" in text
    assert "was paid $90.00 in cash for the part of Procter & Gamble (PG) that became another company" in text
    assert "that became another company" not in stage.prompts["satoshi", "trade"]


def test_calls_to_one_service_are_spaced(stage):
    times = []
    real = stage.transport

    def timed(url, body, seconds):
        if body and "groq" in url:
            times.append(stage.now)
        return real(url, body, seconds)

    stage.transport = timed
    stage.play()
    assert len(times) >= 2
    assert min(b - a for a, b in zip(times, times[1:], strict=False)) >= timedelta(seconds=40)


def test_the_program_alone_ends_a_run_that_lost_its_own_files(stage):
    """A new machine has no scratch folder and still goes on from the work branch."""
    advance(stage.env())
    stage.machine = 9
    assert stage.play().startswith("DONE")
    assert set(stage.record(MONDAY)["characters"]) == set(CHARACTERS) >= set(DUELS)

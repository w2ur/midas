"""The look from outside: late prices, missed sessions, silent characters."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest
import yaml

from tests.v2.helpers import World, evening
from tests.v2.session_world import SEASON, Stage
from v2 import watch
from v2.duel import record
from v2.duel.brains import CONFIG
from v2.duel.calendar import SEASON_2, calendar_of
from v2.duel.cast import CHARACTERS, UNIVERSE, is_crypto
from v2.duel.origin import ASK_PRICES, WORK

ROOT = Path(__file__).parents[2]
MONDAY, WEDNESDAY = date(2027, 2, 1), date(2027, 2, 3)


def at(d, h, m=0):
    return datetime.combine(d, time(h, m), UTC)


class Look:
    """`v2/watch.py` over what a `Stage` published, on disk as a checkout is."""

    def __init__(self, tmp_path):
        folder = tmp_path / "stage"
        folder.mkdir()
        self.stage, self.folder = Stage(folder), tmp_path / SEASON

    def __call__(self, now, progress=None):
        for path, raw in self.stage.github.main.items():
            there = self.folder / path.removeprefix(f"v2/data/{SEASON}/")
            there.parent.mkdir(parents=True, exist_ok=True)
            there.write_bytes(raw)
        self.stage.now = now
        causes, files = watch.look(SEASON, self.folder, self.stage.github.prices(), now, progress)
        for name, raw in files.items():
            self.stage.github.main[f"v2/data/{SEASON}/{name}"] = raw
        self.new = files
        return {c["cause"]: c["details"] for c in causes if c["open"]}


@pytest.fixture
def look(tmp_path):
    return Look(tmp_path)


def test_a_missed_session_alerts_once_and_closes_when_one_is_played(look):
    """Season 1 lost four sessions and nobody was told."""
    assert look(at(MONDAY, 23)) == {}
    assert look(at(date(2027, 2, 2), 13, 29)) == {}  # its retries are not over
    first = look(at(date(2027, 2, 2), 13, 30))
    assert set(first) == {"missed"}
    assert "**2027-02-01**: no run left a trace" in first["missed"]
    assert list(look.new) == ["sessions/2027-02-01.json"]
    # The same cause, said in the same words: the issue gets no second comment.
    assert look(at(date(2027, 2, 2), 23)) == first and look.new == {}
    look.stage.play(evening(WEDNESDAY))
    assert "missed" not in look(at(WEDNESDAY, 23))
    published = {p.rsplit("/", 1)[1].removesuffix(".json"): b
                 for p, b in look.stage.github.main.items() if "/sessions/" in p}
    assert record.disagreements(look.stage.ledger, published) == []


def test_the_cause_comes_from_what_the_runs_left(look):
    look.stage.late["stocks", MONDAY] = None
    look.stage.night(MONDAY)
    left = look.stage.github.work[-1]
    told = look(at(date(2027, 2, 2), 14), left)
    assert "prices missing: stocks of 2027-02-01" in told["missed"]
    rec = look.stage.record(MONDAY)
    assert (rec["status"], len(rec["runs"])) == ("missed", 3)
    # What an older session left says nothing of this one.
    assert "no run left a trace" in look(at(date(2027, 2, 4), 14), left)["missed"]


def test_a_day_of_prices_that_never_came_is_named(look):
    """Season 1's alert on whole missing days closed itself while they were missing."""
    look.stage.late["stocks", MONDAY] = None
    assert look(at(MONDAY, 21, 29)) == {}
    told = look(at(MONDAY, 21, 30))
    assert told["prices"].startswith("- **2027-02-01**, US stocks and funds: 0 of our ")
    # The next day's prices do not close it: Monday's are still needed.
    assert "2027-02-01" in look(at(date(2027, 2, 2), 22))["prices"]
    look.stage.late.clear()
    assert "prices" not in look(at(date(2027, 2, 2), 22))


def test_cryptocurrencies_are_expected_the_next_evening(look):
    look.stage.late["crypto", MONDAY] = None
    assert "prices" not in look(at(date(2027, 2, 2), 19, 59))
    assert "cryptocurrencies" in look(at(date(2027, 2, 2), 20))["prices"]


def test_one_name_missing_is_a_frozen_name_not_a_late_day(look):
    look.stage.world.missing("PG", "02-01")
    assert look(at(MONDAY, 23)) == {}


def test_prices_outside_the_season_alert_nobody(look):
    look.stage.world.bars = lambda t, d: None
    assert look(at(date(2027, 1, 15), 23)) == {}


def test_a_character_silent_twice_is_reported_once_is_not(look):
    look.stage.down.add("pincher")
    look.stage.play(evening(MONDAY))
    assert look(at(MONDAY, 23)) == {}
    look.stage.play(evening(WEDNESDAY))
    assert look(at(WEDNESDAY, 23)) == {"silent": "- **The Penny-Pincher**: none of its models answered"}
    look.stage.down.clear()
    look.stage.play(evening(date(2027, 2, 5)))
    assert look(at(date(2027, 2, 5), 23)) == {}


def test_what_cannot_be_read_is_never_healthy(tmp_path, capsys):
    args = ["--data", str(tmp_path), "--store", str(tmp_path / "none"), "--now", "2027-02-01T23:00+00:00"]
    (tmp_path / SEASON / "sessions").mkdir(parents=True)
    (tmp_path / SEASON / "sessions/2027-01-01.json").write_text("not json")
    assert watch.main(args) == 2
    assert capsys.readouterr().out == ""


def test_before_the_season_the_real_store_raises_nothing(tmp_path, capsys):
    assert watch.main(["--data", str(tmp_path), "--now", "2027-01-20T23:00+00:00", "--record"]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [(c["cause"], c["open"]) for c in lines] == [("prices", False), ("missed", False), ("silent", False), ("mute", False)]
    assert list(tmp_path.iterdir()) == []


# --- timers ----------------------------------------------------------------------------------------


def fires(cron, d):
    """The time a "minute hour * * days" timer fires on that day."""
    minute, hours, _, _, days = cron.split()
    if str(d.isoweekday() % 7) in days.split(","):
        return [at(d, int(h), int(minute)) for h in hours.split(",")]
    return []


def test_the_timers_start_each_of_the_30_sessions_in_time():
    """Season 1 lost a session to a timer set on the wrong days. This holds the times
    written in the repository to the calendar; the timer really set is not readable from
    here, and the watch above is what says that nothing started."""
    timers = CONFIG["timers_utc"]
    span = [date(2027, 1, 25) + timedelta(days=n) for n in range(90)]
    starts = [t for c in timers["session"] for d in span for t in fires(c, d)]
    again = [t for c in timers["retries"] for d in span for t in fires(c, d)]
    for s in SEASON_2.sessions:
        assert record.due(SEASON_2, evening(s)) == s
        assert [t for t in starts if record.due(SEASON_2, t) == s] == [evening(s)]
        assert len([t for t in again if record.due(SEASON_2, t) == s]) == 2
    # The first retry goes on without one silent character, the last without all of them.
    from v2.duel.play import FIRST_RETRY, LAST_TRY

    for s in SEASON_2.sessions:
        left = [SEASON_2.deadline(s) - t for t in again if record.due(SEASON_2, t) == s]
        assert timedelta(hours=2) < left[1] < LAST_TRY < left[0] < FIRST_RETRY < SEASON_2.deadline(s) - evening(s)


def spec(name, in_service=False):
    text = (ROOT / ".github/workflows" / name).read_text("utf-8")
    if in_service:
        a, b = text.index("  # TRIGGERS, begin"), text.index("  # TRIGGERS, end")
        text = text[:a] + re.sub(r"^  # ", "  ", text[a:b].split("\n", 1)[1], flags=re.M) + text[b:]
    return yaml.safe_load(text)


@pytest.mark.parametrize("name", ["v2-watch.yml", "v2-collect.yml"])
def test_nothing_starts_by_itself_before_the_first_trial(name):
    assert set(spec(name)[True]) == {"workflow_dispatch"}


def test_the_triggers_are_right_once_uncommented():
    on = spec("v2-watch.yml", in_service=True)[True]
    assert set(on) == {"workflow_dispatch", "schedule", "workflow_run", "push"}
    cron = on["schedule"][0]["cron"]
    for s in SEASON_2.sessions:
        assert fires(cron, s + timedelta(days=1))[0] > SEASON_2.deadline(s)
    from v2.duel.origin import ASK_PRICES

    assert spec("v2-collect.yml", in_service=True)[True]["push"]["branches"] == [ASK_PRICES]


def test_each_cause_has_its_own_issue_which_closes_by_itself():
    steps = spec("v2-watch.yml")["jobs"]["watch"]["steps"]
    issues = [s for s in steps if s.get("uses") == "./.github/actions/failure-issue"]
    assert len({s["with"]["title"] for s in issues}) == len(issues) == 5
    assert all(s["with"]["title"].startswith("season 2: ") for s in issues)
    for cause, step in zip(("prices", "missed", "silent", "mute"), issues, strict=False):
        assert step["with"]["outcome"] == f"${{{{ steps.look.outputs.{cause} }}}}"
        # When it could not look, it neither opens nor closes.
        assert step["if"] == f"always() && steps.look.outputs.{cause} != ''"
    # That it could not look is said by the job's own state, whatever step failed.
    assert (issues[4]["if"], issues[4]["with"]["outcome"]) == ("always()", "${{ job.status }}")


def test_the_look_step_hands_each_cause_on(tmp_path):
    """The shell of the workflow itself, on the real output of the program."""
    step = next(s for s in spec("v2-watch.yml")["jobs"]["watch"]["steps"] if s.get("id") == "look")
    fake = [{"cause": "prices", "open": True, "details": "- **d**: it's `$(late)`\n- two"},
            {"cause": "missed", "open": False, "details": ""}, {"cause": "silent", "open": False, "details": ""}]
    (tmp_path / "python").write_text("#!/bin/sh\ncat <<'X'\n" + "\n".join(map(json.dumps, fake)) + "\nX\n")
    (tmp_path / "python").chmod(0o755)
    out = tmp_path / "out"
    subprocess.run(["bash", "-e", "-c", step["run"]], check=True, capture_output=True, env={
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(out),
        "OPTION": ""})
    text = out.read_text()
    assert "prices=failure\n" in text and "missed=success\n" in text and "silent=success\n" in text
    assert "prices_details<<WATCH_EOF\n- **d**: it's `$(late)`\n- two\nWATCH_EOF\n" in text


@pytest.mark.parametrize(("asked", "given"), [
    ("collect prices: us close", "-f close_run=us"), ("collect prices: everything", ""), ("", ""),
    ("$(touch planted)", "")])
def test_the_collection_asked_for_is_the_one_started(tmp_path, asked, given):
    (tmp_path / "gh").write_text('#!/bin/sh\necho "$@" > "$OUT"\n')
    (tmp_path / "gh").chmod(0o755)
    run = spec("v2-collect.yml")["jobs"]["collect"]["steps"][0]["run"]
    subprocess.run(["bash", "-e", "-c", run], check=True, cwd=tmp_path, env={
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "OUT": str(tmp_path / "said"), "ASKED": asked, "REPO": "o/r"})
    assert (tmp_path / "said").read_text().strip() == (
        f"workflow run fetch-ohlcv.yml --repo o/r --ref main {given}".strip())
    assert not (tmp_path / "planted").exists()
    inputs = spec("fetch-ohlcv.yml")[True]["workflow_dispatch"]["inputs"]
    assert "us" in inputs["close_run"]["options"]


def test_the_calendar_of_a_rehearsal():
    cal = calendar_of("rehearsal-2027-01-11-2w")
    assert (cal.start, cal.end, len(cal.sessions)) == (date(2027, 1, 11), date(2027, 1, 22), 6)
    for bad in ("rehearsal-2027-01-12-2w", "season-3", "../season-2"):
        with pytest.raises(ValueError):
            calendar_of(bad)
    assert not [t for t in UNIVERSE if is_crypto(t) and World(cal).bars(t, date(2027, 1, 16)) is None]


# --- after the reviews of 29 December ------------------------------------------------------


def test_a_session_played_without_a_single_post_is_reported(look):
    look.stage.down |= {f"{c}:post" for c in CHARACTERS}
    look.stage.night(MONDAY)
    told = look(at(date(2027, 2, 2), 14))
    assert set(told) == {"mute"} and "**2027-02-01**" in told["mute"] and "no post from" in told["mute"]
    look.stage.down.clear()
    look.stage.play(evening(WEDNESDAY))
    assert look(at(WEDNESDAY, 23)) == {}


def test_the_final_score_closes_the_alert_of_the_last_session(look):
    look.stage.play(evening(SEASON_2.sessions[-2]))
    assert "2027-04-09" in look(at(date(2027, 4, 10), 14))["missed"]
    assert look.stage.play(at(date(2027, 4, 12), 21, 50)).startswith("DONE: the season is settled")
    assert look(at(date(2027, 4, 12), 23)) == {}


def test_no_trace_says_the_three_things_it_can_be(look):
    told = look(at(date(2027, 2, 2), 14))["missed"]
    assert "the timer did not start one" in told and "the account was at its limit" in told
    assert "it stopped before it could save anything" in told


def test_the_sessions_own_branches_are_never_merged_into_main():
    """They hold a progress file, or a request for prices: not a session of season 1."""
    listed = spec("auto-merge-session.yml")[True]["push"]["branches"]
    assert listed == ["claude/**", "triggers/**", "!claude/midas-v2-*"]
    assert all(b.startswith("claude/midas-v2-") for b in (ASK_PRICES, WORK))

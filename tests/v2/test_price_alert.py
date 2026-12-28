"""The alert: what `session-integrity` does when a price is frozen in what was pushed.

The job's own shell is run here. What only a real run can prove is GitHub's part: that
the issue is filed and the mail sent.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.v2.helpers import World
from v2.duel import cast
from v2.duel.ledger import dump

ROOT = Path(__file__).parents[2]
JOB = yaml.safe_load((ROOT / ".github/workflows/session-integrity.yml").read_text())["jobs"][
    "frozen-prices"
]
LOOK, FILE = JOB["steps"][-2:]


@pytest.fixture
def look(tmp_path):
    """A checkout holding only season 2, then the step's exit code and its outputs."""
    (tmp_path / "data/market/ohlcv").mkdir(parents=True)
    subprocess.run(["cp", "-R", str(ROOT / "v2"), str(tmp_path / "v2")], check=True)
    ledger = tmp_path / "v2/data/season-2/ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)

    def run(text, script=None):
        ledger.write_text(text)
        if script is not None:
            (tmp_path / "v2/frozen.py").write_text(script)
        out = tmp_path / "out"
        out.write_text("")
        env = dict(PATH=f"{Path(sys.executable).parent}:/usr/bin:/bin", RUNNER_TEMP=str(tmp_path),
                   GITHUB_OUTPUT=str(out))
        done = subprocess.run(["bash", "-e", "-c", LOOK["run"]], cwd=tmp_path, env=env,
                              capture_output=True, text=True)
        return done.returncode, out.read_text()

    run.store = tmp_path / "data/market/ohlcv"
    return run


def test_a_frozen_price_files_an_issue_with_its_name(look):
    world = World()
    world.level("NVDA", "02-04", 12.5)
    world.evening("02-05")
    code, out = look(dump(world.events))
    assert code == 0 and "outcome=failure\n" in out and "NVIDIA (`NVDA`)" in out


def test_nothing_frozen_closes_it(look):
    world = World()
    world.evening("02-05")
    code, out = look(dump(world.events))
    assert code == 0 and "outcome=success\n" in out


def test_a_record_that_cannot_be_read_neither_files_nor_closes(look):
    assert look("{\n") == (2, "")


def test_the_issue_is_the_step_s_answer():
    assert FILE["uses"] == "./.github/actions/failure-issue"
    assert FILE["if"] == "steps.look.outputs.outcome != ''"
    assert FILE["with"]["outcome"] == "${{ steps.look.outputs.outcome }}"
    assert FILE["with"]["details"] == "${{ steps.look.outputs.list }}"


# Regression: 6c53c83fa, for every test below.


def test_a_program_that_crashed_is_not_a_frozen_price(look):
    assert look("", "import nothing_of_that_name\n") == (2, "")


def test_the_alert_describes_main_and_one_run_at_a_time():
    checkout = JOB["steps"][0]
    assert checkout["with"]["ref"] == "main"
    assert JOB["concurrency"] == {"group": "season-2-frozen-prices", "cancel-in-progress": False}


def test_the_state_is_the_names_and_not_the_day_s_price(look):
    """The supplier's price moves every day; that alone is not worth a comment."""
    def state(last, *more):
        world = World()
        world.level("NVDA", "02-04", 12.5)
        for t in more:
            world.level(t, "02-04", 12.5)
        world.evening("02-05")
        for t in cast.UNIVERSE:
            (look.store / f"{t}.jsonl").write_text(json.dumps(
                {"date": "2027-02-05", **dict.fromkeys(("open", "high", "low", "close"), last)}) + "\n")
        out = look(dump(world.events))[1]
        assert f"now says: {last}" in out
        return re.search("^state=(.+)$", out, re.M)[1]

    assert state(12.5) == state(13) != state(13, "KO")
    assert FILE["with"]["state"] == "${{ steps.look.outputs.state }}"


@pytest.mark.parametrize(("last_said", "calls"), [
    ("<!-- state: 42 -->", []), ("<!-- state: 41 -->", ["comment"]),
    ("", ["comment"]), (None, ["comment"]),  # None: GitHub does not answer
])
def test_a_comment_only_when_the_state_changed(tmp_path, last_said, calls):
    script = yaml.safe_load((ROOT / ".github/actions/failure-issue/action.yml").read_text())
    log, gh = tmp_path / "log", tmp_path / "gh"
    log.write_text("")
    (tmp_path / "said").write_text(f"text\r\n{last_said}\r\n")
    gh.write_text(f"""#!/bin/bash
case "$2" in
  list) echo 7;;
  view) {"exit 1" if last_said is None else f"cat {tmp_path}/said"};;
  *) echo "$2" >> {log}; cp "${{@: -1}}" {tmp_path}/body;;
esac
""")
    gh.chmod(0o755)
    env = dict(PATH=f"{tmp_path}:/usr/bin:/bin", RUNNER_TEMP=str(tmp_path), TITLE="t", BODY="b",
               OUTCOME="failure", RUN_URL="u", DETAILS="d", STATE="42")
    subprocess.run(["bash", "-c", script["runs"]["steps"][0]["run"]], env=env, check=True)
    assert log.read_text().split() == calls
    if calls:
        assert "<!-- state: 42 -->" in (tmp_path / "body").read_text()

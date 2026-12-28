"""The alert: what `session-integrity` does when a price is frozen in what was pushed.

The job's own shell is run here. What only a real run can prove is GitHub's part: that
the issue is filed and the mail sent.
"""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.v2.helpers import World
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

    def run(text):
        ledger.write_text(text)
        out = tmp_path / "out"
        out.write_text("")
        env = dict(PATH=f"{Path(sys.executable).parent}:/usr/bin:/bin", RUNNER_TEMP=str(tmp_path),
                   GITHUB_OUTPUT=str(out))
        done = subprocess.run(["bash", "-e", "-c", LOOK["run"]], cwd=tmp_path, env=env,
                              capture_output=True, text=True)
        return done.returncode, out.read_text()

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

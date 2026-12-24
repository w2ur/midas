"""The saved post-mortem answers are what the scripts say today.

The closing page prints ``docs/post-mortem/results/*.json``. These tests run the
scripts again on the committed record and compare. ``coinflip_spread`` takes
minutes and is not run here; its saved answer is checked against ``skill``'s.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.post_mortem import record, write_results

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / write_results.FOLDER
NEEDS_HISTORY = {"cost", "incidents"}
QUICK = sorted(set(write_results.SCRIPTS) - {"coinflip_spread"})


def _shallow() -> bool:
    r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--is-shallow-repository"], capture_output=True, text=True)
    return r.stdout.strip() != "false"


@pytest.mark.parametrize("name", QUICK)
def test_a_saved_answer_is_the_scripts_answer(name):
    if name in NEEDS_HISTORY and _shallow():
        pytest.skip("this script reads commit messages and the clone is shallow")
    fresh = write_results.render(write_results.SCRIPTS[name](ROOT, record.DEFAULT_UNTIL))
    assert (FOLDER / f"{name}.json").read_text(encoding="utf-8") == fresh


def test_every_script_has_a_saved_answer_and_no_other_file_sits_there():
    assert {p.stem for p in FOLDER.glob("*.json")} == set(write_results.SCRIPTS)


def test_the_saved_spread_describes_the_same_books_as_the_skill_answer():
    spread, skill = (json.loads((FOLDER / f"{n}.json").read_text()) for n in ("coinflip_spread", "skill"))
    assert {b["book"]: b["return_pct"] for b in spread["books"]} == {b["book"]: b["return_pct"] for b in skill["books"]}
    assert spread["tosses"] == 1000 and spread["until"] == skill["until"]


def test_nothing_is_written_when_one_script_cannot_answer(tmp_path, capsys):
    assert write_results.main([str(tmp_path), "--only", "readers"]) == 2
    assert not (tmp_path / write_results.FOLDER).exists()
    assert "nothing was written" in capsys.readouterr().err

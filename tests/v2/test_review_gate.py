"""The defects an independent review reproduced on 28 December 2026: gate.

Regression: a392c080f (the first version of season 2). See each test.
"""

import subprocess
from pathlib import Path

import pytest
import yaml

# --- 3. the published-results check covers the whole push -------------------------

WORKFLOW = Path(__file__).parents[2] / ".github/workflows/session-integrity.yml"
ROOT = Path(__file__).parents[2]


def git(repo, *args):
    who = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
           "-c", "protocol.file.allow=always")
    return subprocess.run(["git", "-C", str(repo), *who, *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message, "--allow-empty", "--no-verify")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def origin(tmp_path):
    """A published week of both seasons, on a remote cloned as shallow as CI does."""
    repo = tmp_path / "origin"
    (repo / "v2/data/s").mkdir(parents=True)
    (repo / "data/portfolios/a").mkdir(parents=True)
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    commit(repo, "root")
    (repo / "v2/data/s/posts.jsonl").write_text('{"p": "a"}\n')
    (repo / "data/portfolios/a/snapshots.json").write_text('[{"date": "2027-02-01", "v": 1}]')
    commit(repo, "publish")
    return repo


def ci(origin, tmp_path, before, event="push"):
    """Run the job's own shell steps on a clone made the way the job makes it.
    Returns the exit code of each step, by name."""
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth=2", f"file://{origin}", str(clone))
    for name in ("scripts", "v2"):  # the checks themselves
        (clone / name).mkdir(exist_ok=True)
    for name in ("scripts/check_append_only.py", "v2/check_published.py", "v2/duel"):
        subprocess.run(["cp", "-R", str(ROOT / name), str(clone / name)], check=True)
    codes = {}
    temp = tmp_path / "temp"
    temp.mkdir()
    env = dict(PATH=f"{Path(__import__('sys').executable).parent}:/usr/bin:/bin:/opt/homebrew/bin",
               RUNNER_TEMP=str(temp), BEFORE=before, EVENT=event, HOME=str(tmp_path))
    for step in yaml.safe_load(WORKFLOW.read_text())["jobs"]["append-only"]["steps"]:
        if "run" in step:
            done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=clone, env=env,
                                  capture_output=True, text=True)
            codes[step["name"]] = done.returncode
    return codes


SEASON_1_STEP = "Check published rows are append-only"
SEASON_2_STEP = "Check season 2's published results never change"


def test_a_rewrite_hidden_behind_a_later_commit_of_the_same_push_is_seen(origin, tmp_path):
    before = git(origin, "rev-parse", "HEAD")
    (origin / "v2/data/s/posts.jsonl").write_text('{"p": "rewritten"}\n')
    (origin / "data/portfolios/a/snapshots.json").write_text('[{"date": "2027-02-01", "v": 2}]')
    commit(origin, "rewrite")
    commit(origin, "harmless")
    codes = ci(origin, tmp_path, before)
    assert codes[SEASON_1_STEP] == 1 and codes[SEASON_2_STEP] == 1


def test_a_line_altered_then_put_back_in_one_push_is_seen(origin, tmp_path):
    before, posts = git(origin, "rev-parse", "HEAD"), origin / "v2/data/s/posts.jsonl"
    posts.write_text('{"p": "b"}\n')
    commit(origin, "alter")
    posts.write_text('{"p": "a"}\n')
    commit(origin, "restore")
    commit(origin, "harmless")
    assert ci(origin, tmp_path, before)[SEASON_2_STEP] == 1


def test_a_declared_season_1_restatement_does_not_excuse_its_neighbours(origin, tmp_path):
    before, rows = git(origin, "rev-parse", "HEAD"), origin / "data/portfolios/a/snapshots.json"
    rows.write_text('[{"date": "2027-02-01", "v": 2}]')
    commit(origin, "undeclared")
    rows.write_text('[{"date": "2027-02-01", "v": 3}]')
    commit(origin, "[restate] a declared one")
    assert ci(origin, tmp_path, before)[SEASON_1_STEP] == 1


def test_a_push_of_honest_commits_is_green(origin, tmp_path):
    before = git(origin, "rev-parse", "HEAD")
    for n in range(4):  # more than the clone's depth
        with (origin / "v2/data/s/posts.jsonl").open("a") as fh:
            fh.write(f'{{"p": {n}}}\n')
        commit(origin, f"add {n}")
    assert set(ci(origin, tmp_path, before).values()) == {0}


@pytest.mark.parametrize("before", ["0" * 40, "a" * 40, ""])
def test_an_unknown_starting_point_is_not_a_pass(origin, tmp_path, before):
    commit(origin, "harmless")
    codes = ci(origin, tmp_path, before)
    assert codes[SEASON_1_STEP] != 0 and codes[SEASON_2_STEP] == 2


def test_a_dispatched_run_checks_its_commit_against_the_one_before(origin, tmp_path):
    (origin / "v2/data/s/posts.jsonl").write_text('{"p": "rewritten"}\n')
    commit(origin, "rewrite")
    assert ci(origin, tmp_path, "", event="workflow_dispatch")[SEASON_2_STEP] == 1


def test_a_draft_left_by_a_crash_is_never_published(origin, tmp_path):
    """Regression: 7f6088a27. Git ignores it; committed by force, the gate does too."""
    name = "v2/data/s/ledger.jsonl.tmp"
    assert subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", name]).returncode == 0
    (origin / name).write_text("half a li")
    before = commit(origin, "a draft slipped in")
    (origin / name).unlink()
    commit(origin, "and out")
    assert ci(origin, tmp_path, before)[SEASON_2_STEP] == 0

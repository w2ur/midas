"""Published results never change, and the check that says so can say no."""

import json
import subprocess

import pytest

from tests.v2.helpers import World, buy
from v2.check_published import main
from v2.duel.engine import LedgerError
from v2.duel.ledger import append, dump, load, parse

LEDGER = "v2/data/season-2/ledger.jsonl"


@pytest.fixture
def repo(tmp_path):
    """A repository whose first commit publishes a week, and its second a bit more."""
    world = World()
    world.play("yolo", "02-01", buy("NVDA", 4000, 90))
    world.price("NVDA", "02-02", open=102)
    world.evening("02-05")
    git(tmp_path, "init", "-q")
    append(tmp_path / LEDGER, world.events)
    (tmp_path / "v2/data/season-2/posts.json").write_text("[]")
    commit(tmp_path)
    more = world.evening("02-08")
    append(tmp_path / LEDGER, more)
    commit(tmp_path)
    return tmp_path


def git(repo, *args):
    who = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x", "--allow-empty", "--no-verify")


def check(repo, base="HEAD^", head="HEAD"):
    return main(["--base", base, "--head", head, "--repo", str(repo)])


def test_adding_a_day_is_allowed(repo, capsys):
    assert check(repo) == 0
    assert "2 published file(s) unchanged" in capsys.readouterr().out


def test_an_altered_fill_price_is_refused(repo, capsys):
    """The deliberately altered result: one saved price, 102 turned into 101."""
    path = repo / LEDGER
    events = parse(path.read_text())
    n, fill = next((n, e) for n, e in enumerate(events, 1) if e["kind"] == "fill")
    assert fill["price"] == 102
    fill["price"] = 101.0
    path.write_text(dump(events))
    commit(repo)
    assert check(repo) == 1
    out = capsys.readouterr().out
    assert f"line {n} was published, then changed" in out
    assert "does not add up" in out and "shares times price" in out


def test_an_altered_score_is_refused_even_when_nothing_was_published_before(repo, capsys):
    path = repo / LEDGER
    events = parse(path.read_text())
    score = next(e for e in events if e["kind"] == "score")
    score["week_score"]["yolo"] += 1
    path.write_text(dump(events))
    commit(repo)
    git(repo, "checkout", "-q", "--orphan", "fresh")
    commit(repo)
    empty = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-t", "tree", "-w", "/dev/null"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert check(repo, base=empty) == 1
    assert "the score of week 1 does not add up" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["cut", "remove", "rename", "edit-json"])
def test_other_ways_to_change_what_was_published(repo, change):
    path = repo / LEDGER
    if change == "cut":
        path.write_text(dump(parse(path.read_text())[:-1]))
    elif change == "remove":
        path.unlink()
    elif change == "rename":
        path.rename(path.with_name("ledger-old.jsonl"))
    else:
        (repo / "v2/data/season-2/posts.json").write_text("[1]")
    commit(repo)
    assert check(repo) == 1


def test_a_check_that_cannot_run_is_not_a_pass(repo, tmp_path_factory):
    assert check(repo, base="no-such-commit") == 2
    assert check(tmp_path_factory.mktemp("not-a-repo")) == 2


def test_nothing_published_yet_says_so(tmp_path, capsys):
    git(tmp_path, "init", "-q")
    commit(tmp_path)
    commit(tmp_path)
    assert check(tmp_path) == 0
    assert "nothing was published" in capsys.readouterr().out


# --- the ledger file ------------------------------------------------------------


def test_saving_the_same_events_twice_is_refused(repo):
    path, before = repo / LEDGER, (repo / LEDGER).read_bytes()
    fill = next(e for e in parse(before.decode()) if e["kind"] == "fill")
    with pytest.raises(LedgerError, match="saved twice"):
        append(path, [fill])
    assert path.read_bytes() == before


def test_a_day_settled_by_two_programs_is_saved_once(tmp_path):
    path, one, two = tmp_path / "ledger.jsonl", World(), World()
    append(path, one.events)
    append(path, one.evening("02-01"))
    with pytest.raises(LedgerError, match="settled twice"):
        append(path, two.evening("02-01"))
    append(path, one.play("yolo", "02-01"))
    with pytest.raises(LedgerError, match="already played"):
        append(path, two.play("yolo", "02-01"))


def test_a_damaged_line_stops_everything(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"kind": "open"')
    with pytest.raises(LedgerError, match="cut short"):
        load(path)
    path.write_text('{"kind": \n')
    with pytest.raises(LedgerError, match="line 1 is not readable"):
        load(path)
    path.write_text(json.dumps({"kind": "fill", "account": "yolo", "id": "1"}) + "\n")
    with pytest.raises(LedgerError, match="line 1 does not fit"):
        load(path)


def test_the_gate_runs_on_every_commit_that_reaches_main():
    """Regression guard: a check nobody runs is no check."""
    from pathlib import Path

    import yaml

    flow = yaml.safe_load(
        (Path(__file__).parents[2] / ".github/workflows/session-integrity.yml").read_text("utf-8")
    )
    steps = [s.get("run", "") for s in flow["jobs"]["append-only"]["steps"]]
    assert 'python v2/check_published.py --base "$before" --head "$after"' in "\n".join(steps)

"""Git as a session uses it, on two real repositories in a temporary folder."""

from __future__ import annotations

import json
import subprocess

import pytest

from v2.duel.origin import ASK_PRICES, WORK, Offline, Origin, Taken

LEDGER, TOLD = "v2/data/season-2/ledger.jsonl", "v2/data/season-2/sessions/2027-02-01.json"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def github(tmp_path):
    seed, hub = tmp_path / "seed", tmp_path / "hub.git"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    git(seed, "config", "user.email", "t@example.com")
    git(seed, "config", "user.name", "t")
    (seed / "v2").mkdir()
    (seed / "data/market/ohlcv").mkdir(parents=True)
    (seed / "v2/splits.json").write_text("{}")
    bar = {"date": "2027-02-01", "open": 1, "high": 1, "low": 1, "close": 1}
    (seed / "data/market/ohlcv/PG.jsonl").write_text(json.dumps(bar) + "\n")
    (seed / "README.md").write_text("hello")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "start")
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(hub))
    git(seed, "remote", "add", "origin", str(hub))
    return hub


@pytest.fixture
def machine(tmp_path, github):
    def new(name):
        repo = tmp_path / name
        git(tmp_path, "clone", "-q", "--depth", "1", f"file://{github}", str(repo))
        scratch = repo / "scratch"
        scratch.mkdir()
        return Origin(repo, scratch, lambda seconds: None)

    return new


def files(*pairs):
    return lambda: dict(pairs)


def test_a_session_lands_whole_in_one_commit(machine, github):
    a = machine("a")
    a.publish(files((LEDGER, b"one\n"), (TOLD, b"{}\n")), "chore(v2): session")
    assert git(github, "rev-list", "--count", "main") == "2"
    assert git(github, "show", "--name-only", "--format=%an <%ae>", "main").split("\n\n") == [
        "Claude <noreply@anthropic.com>", f"{LEDGER}\n{TOLD}"]
    assert a.read(LEDGER) == b"one\n" and a.folder("v2/data/season-2/sessions") == {"2027-02-01.json": b"{}\n"}
    assert a.read("v2/nothing") is None and a.folder("v2/nothing") == {}


def test_nothing_else_of_the_checkout_is_published(machine, github):
    """Whatever a subagent wrote in the repository stays on the machine."""
    a = machine("a")
    (a.repo / "README.md").write_text("changed")
    (a.repo / "planted.py").write_text("print('hi')")
    git(a.repo, "add", "-A")
    a.publish(files((LEDGER, b"one\n")), "m")
    assert git(github, "show", "main:README.md") == "hello"
    assert "planted.py" not in git(github, "ls-tree", "-r", "--name-only", "main")


def test_main_moving_is_followed_and_the_files_are_built_again(machine, github):
    a, b = machine("a"), machine("b")
    built = []

    def build():
        built.append(a.read("other.txt"))
        if len(built) == 1:
            b.publish(files(("other.txt", b"x")), "somebody else")
        return {LEDGER: b"one\n"}

    a.publish(build, "m")
    assert built == [None, b"x"]
    assert git(github, "show", "main:other.txt") == "x"
    assert git(github, "show", f"main:{LEDGER}") == "one"


def test_a_refused_push_is_a_failure_never_a_silence(machine, github):
    hook = github / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\necho token=secret >&2\nexit 1\n")
    hook.chmod(0o755)
    a = machine("a")
    with pytest.raises(Offline, match="main refused the session"):
        a.publish(files((LEDGER, b"one\n")), "m")
    with pytest.raises(Offline) as why:
        a.save({"session": "s"}, None, [], lambda: None)
    assert "secret" not in str(why.value)


def test_progress_passes_from_one_machine_to_the_next(machine, github):
    a, b = machine("a"), machine("b")
    assert a.progress() == (None, None)
    tip = a.save({"session": "s", "n": 1}, None, [], lambda: None)
    tip = a.save({"session": "s", "n": 2}, tip, [], lambda: None)
    assert b.progress() == (tip, {"session": "s", "n": 2})
    assert git(github, "ls-tree", "-r", "--name-only", WORK).split() == ["progress.json", "site/vercel.json"]
    # Regression: 0af59945d, where every step of a session was a failed Vercel deployment.
    assert json.loads(git(github, "show", f"{WORK}:site/vercel.json")) == {"git": {"deploymentEnabled": False}}
    b.save({"session": "s", "n": 3}, tip, [], lambda: None)
    with pytest.raises(Taken):
        a.save({"session": "s", "n": 4}, tip, [], lambda: None)
    assert b.progress()[1]["n"] == 3


def test_a_push_that_landed_but_was_reported_as_failed_is_ours(machine, monkeypatch):
    a = machine("a")
    push = a._push
    monkeypatch.setattr(a, "_push", lambda commit, branch: push(commit, branch) and False)
    tip = a.save({"session": "s"}, None, [], lambda: None)
    assert a.progress()[0] == tip
    a.publish(files((LEDGER, b"one\n")), "m")
    assert a.read(LEDGER) == b"one\n"


def test_no_network_is_not_mistaken_for_no_branch(machine, github):
    """Taken for an empty branch, a cut of the network would start the session again."""
    a = machine("a")
    a.save({"session": "s"}, None, [], lambda: None)
    github.rename(github.with_name("gone.git"))
    with pytest.raises(Offline):
        a.progress()
    with pytest.raises(Offline):
        a.refresh()


def test_asking_for_prices_pushes_main_as_it_is(machine, github):
    a = machine("a")
    a.ask_prices("us close")
    a.ask_prices("everything")
    assert git(github, "log", "--format=%s", "-2", ASK_PRICES) == "collect prices: everything\ncollect prices: us close"
    assert git(github, "rev-parse", f"{ASK_PRICES}^{{tree}}") == git(github, "rev-parse", "main^{tree}")
    assert git(github, "rev-list", "--count", "main") == "1"


def test_prices_are_those_of_main_not_of_the_checkout(machine, github):
    from datetime import date

    a, b = machine("a"), machine("b")
    bar = {"date": "2027-02-02", "open": 7, "high": 7, "low": 7, "close": 7}
    b.publish(files(("data/market/ohlcv/PG.jsonl", (json.dumps(bar) + "\n").encode())), "prices")
    a.refresh()
    assert a.prices().bar("PG", date(2027, 2, 2))["close"] == 7
    assert a.prices().bar("NVDA", date(2027, 2, 2)) is None


def test_a_changed_program_is_seen(machine):
    a = machine("a")
    assert not a.tampered()
    (a.repo / "v2/planted.py").write_text("")
    assert a.tampered()


def test_the_scratch_folder_is_ignored_by_git():
    """Else every run would look tampered with after its first command."""
    from v2.session import ROOT, SCRATCH

    assert subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", str(SCRATCH / "x")]).returncode == 0


# --- its own push, whatever happened to the answer. Regression: 13fe3f24d ---------------------


def test_the_id_is_on_disk_before_the_push(machine, monkeypatch):
    a, sent, kept = machine("a"), [], []
    push = a._push
    monkeypatch.setattr(a, "_push", lambda c, b: (kept[-1] == [c]) and push(c, b))
    tip = a.save({"session": "s"}, None, sent, lambda: kept.append(list(sent)))
    assert a.progress()[0] == tip and sent == []


def test_a_push_whose_answer_was_lost_is_built_upon(machine, monkeypatch):
    a, sent = machine("a"), []
    push, fetch = a._push, a._fetch

    def cut(*args):
        raise Offline("git ls-remote failed")

    monkeypatch.setattr(a, "_push", lambda c, b: push(c, b) and False)
    monkeypatch.setattr(a, "_fetch", cut)
    with pytest.raises(Offline):
        a.save({"session": "s", "n": 1}, None, sent, lambda: None)
    monkeypatch.setattr(a, "_push", push)
    monkeypatch.setattr(a, "_fetch", fetch)
    tip = a.save({"session": "s", "n": 2}, None, sent, lambda: None)
    assert a.progress() == (tip, {"session": "s", "n": 2})


def test_publication_waits_between_two_tries(machine, github):
    hook = github / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    a, waits = machine("a"), []
    a.sleep = waits.append
    with pytest.raises(Offline):
        a.publish(files((LEDGER, b"one\n")), "m")
    assert len(waits) == 4 and min(waits) >= 5

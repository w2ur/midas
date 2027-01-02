"""The repository on GitHub, as a session uses it. Plain git, nothing else.

Two branches. `main` receives a session once, whole. The work branch receives
`progress.json` after every step, so that another run can go on from there.

No file of the checkout is ever committed: a commit is built from `origin/main` and from
the bytes given here, so nothing a subagent may have written can be published.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from v2.duel.cast import UNIVERSE
from v2.duel.prices import Prices, known_splits

WORK = "claude/midas-v2-progress"
#: A push to this one starts the price collection again: `.github/workflows/v2-collect.yml`.
ASK_PRICES = "claude/midas-v2-prices"
_MAIN, _WORK, _ASKED = "refs/midas/main", "refs/midas/work", "refs/midas/asked"
#: Vercel builds a preview of every branch from its `site/`. The work branch has none, so
#: each step would be a failed deployment: this file, read from the commit pushed, stops it.
_NO_SITE = {"site/vercel.json": b'{"git":{"deploymentEnabled":false}}\n'}
WHO = {"NAME": "Claude", "EMAIL": "noreply@anthropic.com"}
TRIES = 5
#: No housekeeping behind our back: it repacks while the next command writes.
_QUIET = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")


class Taken(RuntimeError):
    """Another run is playing this session, or has published it."""


class Offline(RuntimeError):
    """GitHub did not answer, or refused."""


class Origin:
    def __init__(self, repo: Path, scratch: Path, sleep: Callable[[float], None] = time.sleep) -> None:
        self.repo, self.scratch, self.sleep = repo, scratch, sleep

    def _git(self, *args: str, data: bytes | None = None, index: str | None = None) -> bytes:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        env |= {f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER") for k, v in WHO.items()}
        if index:
            env["GIT_INDEX_FILE"] = index
        try:
            return subprocess.run(
                ["git", "-C", str(self.repo), *_QUIET, *args], input=data, env=env,
                capture_output=True, check=True, timeout=180,
            ).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            # The command's name only: what git prints may hold an address or a token.
            raise Offline(f"git {args[0]} failed") from exc

    def _fetch(self, branch: str, ref: str) -> str | None:
        """The branch's tip, or None when it does not exist. Never None for a failure."""
        if not self._git("ls-remote", "origin", f"refs/heads/{branch}").strip():
            return None
        self._git("fetch", "-q", "--no-tags", "origin", f"+refs/heads/{branch}:{ref}")
        return self._git("rev-parse", ref).decode().strip()

    def _push(self, commit: str, branch: str) -> bool:
        try:
            self._git("push", "-q", "origin", f"{commit}:refs/heads/{branch}")
            return True
        except Offline:
            return False

    # -- main --

    def refresh(self) -> str:
        if (tip := self._fetch("main", _MAIN)) is None:
            raise Offline("main was not found")
        return tip

    def read(self, path: str) -> bytes | None:
        """A file of `main` as last fetched."""
        found = self._git("ls-tree", "-z", _MAIN, "--", path)
        return self._git("cat-file", "blob", found.split()[2].decode()) if found else None

    def folder(self, path: str) -> dict[str, bytes]:
        """The files directly in a folder of `main`: name -> bytes."""
        names = self._git("ls-tree", "-z", "--name-only", _MAIN, "--", f"{path}/").decode()
        return {n.rsplit("/", 1)[1]: self.read(n) for n in names.split("\0") if n}

    def prices(self) -> Prices:
        """The prices and the splits of `main`, not those of this checkout, which is as
        old as the start of the run."""
        store = self.scratch / "prices"
        store.mkdir(parents=True, exist_ok=True)
        for ticker in UNIVERSE:
            raw = self.read(f"data/market/ohlcv/{ticker}.jsonl")
            path = store / f"{ticker}.jsonl"
            path.write_bytes(raw) if raw is not None else path.unlink(missing_ok=True)
        splits = self.scratch / "splits.json"
        splits.write_bytes(self.read("v2/splits.json") or b"")
        return Prices(store, known_splits(splits))

    def publish(self, build: Callable[[], Mapping[str, bytes]], message: str) -> None:
        """Land the files `build` gives in one commit on `main`, then read them back.

        `build` is called again each time `main` moved, with the new `main` already
        fetched: it decides whether the files still fit. Season 1's programs push there
        too, so there is a pause between two tries.
        """
        for n in range(TRIES):
            if n:
                self.sleep(5 * 2 ** (n - 1))  # 75 seconds in all
            tip = self.refresh()
            files = build()
            if all(self.read(p) == b for p, b in files.items()):
                return  # a push that landed although it was reported as failed
            self._push(self._commit(tip, files, message, [tip]), "main")
            self.refresh()
            if all(self.read(p) == b for p, b in files.items()):
                return
        raise Offline("main refused the session")

    def _commit(self, tree: str | None, files: Mapping[str, bytes], message: str, parents: list[str]) -> str:
        with tempfile.TemporaryDirectory() as folder:
            index = str(Path(folder) / "index")
            self._git("read-tree", *([tree] if tree else ["--empty"]), index=index)
            for path, raw in files.items():
                blob = self._git("hash-object", "-w", "--stdin", data=raw).decode().strip()
                self._git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", index=index)
            made = self._git("write-tree", index=index).decode().strip()
        links = [x for p in parents for x in ("-p", p)]
        return self._git("commit-tree", made, *links, "-m", message).decode().strip()

    # -- the work branch --

    def progress(self) -> tuple[str | None, dict | None]:
        tip = self._fetch(WORK, _WORK)
        return tip, json.loads(self._git("show", f"{_WORK}:progress.json")) if tip else None

    def save(self, progress: Mapping, tip: str | None, sent: list[str], keep: Callable[[], None]) -> str:
        """Push `progress` on top of `tip`, and give the new tip. Its commit holds that
        file and `_NO_SITE`: no workflow and no deployment starts on it.

        `sent` lists the commits pushed whose arrival is not known. `keep` writes it to
        disk before each push: a run that is cut, or gets no answer, then knows its own
        commit when it finds it there."""
        raw = (json.dumps(progress, allow_nan=False) + "\n").encode()
        for _ in range(2):
            commit = self._commit(None, {"progress.json": raw, **_NO_SITE}, f"progress: {progress['session']}",
                                  [tip] if tip else [])
            sent.append(commit)
            keep()
            landed = self._push(commit, WORK)
            there = commit if landed else self._fetch(WORK, _WORK)  # raises Offline when that is why
            if there == commit:
                sent.clear()
                return commit
            if there != tip and there not in sent:
                raise Taken("another run is playing this session")
            if there == tip:
                break
            tip = there  # an earlier push of ours had landed: build on it
        raise Offline("the work branch refused the progress")

    def ask_prices(self, what: str) -> None:
        """Start the collection again: "us close" or "everything". The commit holds
        `main` as it is, whose own workflow file then runs and reads the message."""
        tip, last = self.refresh(), self._fetch(ASK_PRICES, _ASKED)
        commit = self._commit(tip, {}, f"collect prices: {what}", [last or tip])
        if not self._push(commit, ASK_PRICES):
            raise Offline("the collection could not be started again")

    # -- the checkout --

    def tampered(self) -> bool:
        """Has something changed the program itself since the checkout?"""
        return bool(self._git("status", "--porcelain", "--", "v2", ".claude/agents").strip())

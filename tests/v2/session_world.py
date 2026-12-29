"""A whole season without a model, a network or a clock: everything a session touches.

`Stage` holds a fake GitHub, prices that cost 100 dollars unless a test says otherwise,
characters that answer by rule, and the time. `Stage.play` does what the conductor does.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path

from tests.v2.helpers import World, evening
from v2.duel import brains, record
from v2.duel.cast import CHARACTERS, DUELS, LISTS
from v2.duel.origin import Offline, Taken
from v2.duel.play import Env, advance

SEASON = "season-2"
ALL_NIGHT = (timedelta(0), timedelta(hours=6), timedelta(hours=13))


class Prices:
    """What `v2.duel.prices.Prices` gives, over a `World`. `late` hides a day until a time."""

    def __init__(self, stage) -> None:
        self.stage, self.splits = stage, stage.world.splits

    def bar(self, ticker, day):
        for (part, hidden), until in self.stage.late.items():
            if day == hidden and (part == "crypto") == ticker.endswith("-USD") and (
                until is None or self.stage.now < until):
                return None
        return self.stage.world.bars(ticker, day)

    def history(self, ticker, day):
        if ticker in self.stage.unreadable:
            raise ValueError(f"1 line(s) of {ticker}'s file cannot be read")
        days = (day - timedelta(days=n) for n in range(230, -1, -1))
        return [b["close"] for d in days if (b := self.stage.world.bars(ticker, d))]


class GitHub:
    """The two branches, in memory. Same methods as `v2.duel.origin.Origin`."""

    def __init__(self, stage) -> None:
        self.stage = stage
        self.main: dict[str, bytes] = {}
        self.work: list[dict] = []
        self.asked: list[tuple[datetime, str]] = []
        self.commits: list[list[str]] = []
        self.down = False
        self.on_save = lambda n, landed: None  # a test cuts the run here
        self.dirty = False

    def _up(self):
        if self.down:
            raise Offline("git push failed")

    def refresh(self):
        self._up()
        return "tip"

    def read(self, path):
        return self.main.get(path)

    def folder(self, path):
        return {p.rsplit("/", 1)[1]: b for p, b in self.main.items() if p.rsplit("/", 1)[0] == path}

    def prices(self):
        return Prices(self.stage)

    def publish(self, build, message):
        self._up()
        files = build()
        for path, raw in files.items():
            old = self.main.get(path)
            assert old is None or (path.endswith(".jsonl") and raw.startswith(old)), f"{path} was changed"
        self.main |= files
        self.commits.append(sorted(files))

    def progress(self):
        self._up()
        return (str(len(self.work)), deepcopy(self.work[-1])) if self.work else (None, None)

    def save(self, progress, tip, sent, keep):
        self._up()
        sent.append(str(len(self.work) + 1))
        keep()
        if tip != (str(len(self.work)) if self.work else None):
            raise Taken("another run is playing this session")
        self.on_save(len(self.work) + 1, False)
        self.work.append(json.loads(json.dumps(progress)))
        mine = len(self.work)
        self.on_save(mine, True)
        sent.clear()
        return str(mine)

    def ask_prices(self, what):
        self.asked.append((self.stage.now, what))

    def tampered(self):
        return self.dirty


class Stage:
    def __init__(self, tmp_path, config=None, world=None) -> None:
        self.world = world or World()
        self.tmp, self.machine = tmp_path, 0
        self.config = config or {**brains.CONFIG, "seasons": [SEASON]}
        self.late: dict[tuple[str, date], datetime | None] = {}
        self.unreadable: set[str] = set()
        self.github = GitHub(self)
        self.now = evening(date(2027, 2, 1))
        self.down: set[str] = set()  # characters, or "reader", that do not answer
        self.says: dict[str, object] = {}  # what a character answers instead of its rule
        self.asked: list[tuple[str, str]] = []  # (who, kind) for every call to a model
        self.prompts: dict[tuple[str, str], str] = {}  # the last prompt of each

    # -- the models --

    def answer(self, who, prompt):
        kind = self.kind(prompt)
        self.asked.append((who, kind))
        self.prompts[who, kind] = prompt
        if who in self.down or f"{who}:{kind}" in self.down:
            return None
        said = self.says.get(f"{who}:{kind}", self.says.get(kind))
        if callable(said):
            said = said(prompt)
        if said is not None:
            return said
        return getattr(self, f"_{kind}")(who, prompt)

    @staticmethod
    def kind(prompt):
        for mark, kind in (("Place your orders", "trade"), ("Write one public post", "post"), ("Reply, ", "reply"),
                           ("you rewrite its public biography", "bio"), ("Translate each text", "translate"),
                           ("You check one post", "judge")):
            if mark in prompt:
                return kind
        raise AssertionError(prompt[:200])

    def _trade(self, who, prompt):
        """Buys a name it does not hold while it can, and says so."""
        t = LISTS[who][len(re.findall(r"^- .* worth \$", prompt, re.M)) % len(LISTS[who])]
        return {"orders": [{"action": "BUY", "ticker": t, "usd": 900, "stop": 90, "limit": None,
                            "why": f"I like it for 900 dollars, says {CHARACTERS[who]}"}],
                "private_thought": "I am not sure.", "notebook": "I owe one to Eddie."}

    def _post(self, who, prompt):
        others = [c for c in DUELS if c != who]
        target = others[list(CHARACTERS).index(who) % len(others)]
        return {"text": f"{CHARACTERS[target]} shops with his eyes closed.", "target": CHARACTERS[target],
                "ticker": None}

    def _reply(self, who, prompt):
        return {"text": "I heard that."}

    def _bio(self, who, prompt):
        return {"text": f"Lost to {CHARACTERS[who]}, and knows it."}

    def _translate(self, who, prompt):
        items = json.loads(prompt[prompt.rindex("\n\n{"):])
        return {i: f"[{v['into']}] {v['text']}" for i, v in items.items()}

    def _judge(self, who, prompt):
        return {"verdict": "keep", "why": ""}

    def transport(self, url, body, seconds):
        if body is None:
            return 503, "down"
        who = "frenchie" if "mistral" in url else "pincher"
        data = self.answer(who, body["messages"][0]["content"])
        if data is None:
            return 429, "busy, organization org_secret"
        return 200, json.dumps({"model": body["model"], "choices": [{"message": {"content": json.dumps(data)}}]})

    # -- the conductor --

    def env(self):
        def sleep(seconds):
            self.now += timedelta(seconds=seconds)

        scratch = self.tmp / f"machine-{self.machine}"
        scratch.mkdir(exist_ok=True)
        return Env(self.github, scratch, lambda: self.now, sleep, self.config, self.transport)

    def play(self, at=None, most=80):
        """One cloud session, on a new machine: what its last command printed."""
        self.machine += 1
        self.now = at or self.now
        env = self.env()
        for _ in range(most):
            lines = advance(env)
            if lines[0].startswith(("DONE", "STOP")):
                return lines[0]
            for line in lines:
                if line.startswith("DISPATCH"):
                    self.subagent(line)
        raise AssertionError(f"still going after {most} commands: {lines}")

    def subagent(self, line):
        agent, given, out = re.fullmatch(
            r"DISPATCH (duel-voice|duel-reader): Read (\S+) and write your answer to (\S+)", line).groups()
        prompt = Path(given).read_text("utf-8")
        who = "reader" if agent == "duel-reader" else next(
            c for c, n in CHARACTERS.items() if prompt.startswith(f"You are {n},"))
        if (data := self.answer(who, prompt)) is not None:
            Path(out).write_text(data if isinstance(data, str) else json.dumps(data), "utf-8")

    def night(self, session):
        """The session and its two retries, at their real times."""
        start = evening(session)
        return [self.play(start + later) for later in ALL_NIGHT]

    # -- what is published --

    def record(self, session):
        raw = self.github.main.get(record.record_path(SEASON, session))
        return json.loads(raw) if raw else None

    @property
    def ledger(self):
        return self.github.main.get(record.ledger_path(SEASON), b"")


"""One session, from the prices to the publication, one saved step after another.

`advance` does all it can, then says one thing to whoever runs it:

- `DISPATCH <agent>: <prompt>` lines: launch these subagents, then call again;
- `CONTINUE`: call again now;
- `STOP: <why>`: this run can do no more; a later one goes on from here;
- `DONE: <what>`: nothing is left to do.

What is finished is in the *progress*, a dict pushed to the work branch after each step.
It holds the ledger lines to add and each character's answer, checked. A step found in it
is never played again. What is unfinished (prompts sent, tries, answers not read yet)
stays in this machine's scratch folder and is lost with it.

Nothing here decides anything about an order: `v2.duel.engine` does.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from v2.duel import brains, prompts, record
from v2.duel.calendar import calendar_of
from v2.duel.cast import CHARACTERS, COMPANIES, DUELS, MACHINES, is_crypto
from v2.duel.engine import (
    COIN_SEED,
    Event,
    PricesNotReady,
    Season,
    open_season,
    pending_steps,
    percent,
    run_machines,
    settle_for_session,
    submit,
)
from v2.duel.ledger import LedgerError, dump, parse, replay
from v2.duel.origin import Offline, Origin, Taken
from v2.duel.textcheck import (
    check_post,
    figures_of,
    plain_problem,
    public_reason,
    translation_problem,
)

#: One command must end within ten minutes in the cloud.
COMMAND = timedelta(minutes=9)
#: No new call to an outside model this long after the command began.
LATE_IN_COMMAND = timedelta(minutes=2)
#: How long one run waits for prices, and how often it starts the collection again.
PATIENCE, ASK_AGAIN = timedelta(minutes=75), timedelta(minutes=30)
#: Before this, a silent duel character holds the session for the next run. After it, the
#: session goes on without that character if another one of the five answered.
FIRST_RETRY = timedelta(hours=12)
#: This close to the deadline no other run will come: the silent ones sit out, all five too.
LAST_TRY = timedelta(hours=3)
#: And this close, nobody is waited for any more.
HURRY = timedelta(minutes=20)
#: A text longer than this is not an answer to what was asked.
LONGEST = 600
#: What of an order is not its reason: a ticker, an amount. And how many orders are read.
SHORT, MOST_ORDERS = 80, 20
MOST_ATTACKS = 2
#: GitHub does not answer: how many commands in a row try again, and how far apart.
MOST_OFFLINE, OFFLINE = 5, timedelta(minutes=2)


class Pending(Exception):
    """Subagents were asked: nothing more can be done before they answer."""


class Wait(Exception):
    def __init__(self, until: datetime) -> None:
        self.until = until


class Stop(Exception):
    """This run ends here. The reason is recorded and may be published."""


@dataclass
class Env:
    origin: Origin
    scratch: Path
    now: Callable[[], datetime]
    sleep: Callable[[float], None]
    config: Mapping[str, Any] = field(default_factory=lambda: brains.CONFIG)
    transport: brains.Transport = brains.curl


def advance(env: Env) -> list[str]:
    run = _Run(env)
    offline = env.scratch / "offline"  # how many commands in a row found GitHub down
    try:
        try:
            return run.go()
        finally:
            if not isinstance(sys.exception(), Offline):
                offline.unlink(missing_ok=True)
    except Pending:
        return run.dispatches
    except Wait as wait:
        left = min(wait.until - env.now(), COMMAND - (env.now() - run.began))
        env.sleep(max(0.0, left.total_seconds()))
        return ["CONTINUE"]
    except Taken as exc:
        return [f"STOP: {exc}"]
    except Offline as exc:
        tries = int(offline.read_text("utf-8")) if offline.exists() else 0
        late = run.session is not None and run._left() <= 2 * OFFLINE
        if tries >= MOST_OFFLINE or late:
            offline.unlink(missing_ok=True)
            run.fail(str(exc))
            return [f"STOP: {exc}"]
        offline.write_text(str(tries + 1), "utf-8")
        run.remember(str(exc))
        env.sleep(OFFLINE.total_seconds())
        return ["CONTINUE"]
    except Stop as exc:
        run.fail(str(exc))
        return [f"STOP: {exc}"]
    except Exception as exc:  # noqa: BLE001 - whatever broke, the next run must know
        where = exc.__traceback__
        while where.tb_next:
            where = where.tb_next
        # Never the message: it may quote a character, and the reader is a model.
        what = f"{type(exc).__name__} at {Path(where.tb_frame.f_code.co_filename).name}:{where.tb_lineno}"
        run.fail(f"the program broke: {what}")
        return [f"STOP: the program broke: {what}"]


class _Run:
    def __init__(self, env: Env) -> None:
        self.env, self.origin = env, env.origin
        self.began = env.now()
        self.dispatches: list[str] = []
        self.progress: dict | None = None
        self.season_name, self.cal, self.session = "", None, None
        self._season: tuple[int, Season] | None = None

    # -- finding the session --

    def go(self) -> list[str]:
        now = self.env.now()
        if self.origin.tampered():
            raise Stop("the program's own files were changed in this checkout")
        found = [(name, cal, s) for name in self.env.config["seasons"]
                 if (s := record.due(cal := calendar_of(name), now))]
        if not found:
            return self._final_score(now)
        self.season_name, self.cal, self.session = found[0]
        self.origin.refresh()
        self._read_main()
        if (there := self.records.get(str(self.session))) is not None:
            return [f"DONE: the session of {self.session} is already {there['status']}."]
        self._open_progress()
        self._settle()
        self._trades()
        self._posts()
        self._replies()
        self._bios()
        self._translate()
        self._publish()
        return [f"DONE: the session of {self.session} is published."]

    def _final_score(self, now: datetime) -> list[str]:
        """No session is due. If the season's last one was lost, its last days are not
        settled and its final score does not exist: settle them, alone."""
        for name in self.env.config["seasons"]:
            cal = calendar_of(name)
            if now < cal.deadline(cal.end):
                continue
            self.season_name, self.cal = name, cal
            self.origin.refresh()
            self._read_main()
            season = replay(parse(self.base.decode()))
            if not season.books or not pending_steps(season, cal):
                continue
            prices = self.origin.prices()
            try:
                _, events = settle_for_session(season, cal, prices.bar, cal.end, now, prices.splits)
            except PricesNotReady as exc:
                self.origin.ask_prices("everything")
                raise Stop(f"prices missing: {exc}") from exc
            before = self.base

            def build() -> dict[str, bytes]:
                self._read_main()
                ledger = before + dump(events).encode()
                if self.base == ledger:
                    raise Taken("the season is settled already")
                if self.base != before:
                    raise Stop("the ledger changed on main while the season was being settled")
                return self._checked_files(ledger, {})

            self.origin.publish(build, f"chore(v2): settle {name} to its last day")
            return ["DONE: the season is settled to its last day."]
        return ["DONE: no session is due."]

    def _read_main(self) -> None:
        self.base = self.origin.read(record.ledger_path(self.season_name)) or b""
        raw = self.origin.folder(f"v2/data/{self.season_name}/sessions")
        self.records = {n.removesuffix(".json"): json.loads(b) for n, b in sorted(raw.items())}

    # -- progress --

    @property
    def folder(self) -> Path:
        return self.env.scratch / f"{self.season_name}-{self.session}"

    def _open_progress(self) -> None:
        tip, there = self.origin.progress()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "local.json"
        if path.exists():
            self.local = json.loads(path.read_text("utf-8"))
            if tip not in (self.local["tip"], *self.local["sent"]):
                raise Taken("another run is playing this session")
            self.local["tip"] = tip
            self.progress = json.loads((self.folder / "progress.json").read_text("utf-8"))
        else:
            self.local = {"tip": tip, "began": self.began.isoformat(), "tries": {}, "again": {}, "asked": None,
                          "sent": []}
            fresh = {
                "season": self.season_name, "session": str(self.session), "runs": [], "failures": [],
                "base": record.fingerprint(self.base), "events": [], "settled": None, "answers": {},
                "translations": {}, "refused": {}, "passes": 0,
            }
            mine = there and (there["season"], there["session"]) == (self.season_name, str(self.session))
            self.progress = there if mine else fresh
            self.progress["runs"].append(self.began.isoformat())
            self._save()  # this is what stops an older run still alive
        if self.progress["base"] != record.fingerprint(self.base):
            raise Stop("the ledger changed on main while this session was being played")

    def _save(self) -> None:
        """Keep the progress here, then on the work branch. If GitHub does not answer the
        run goes on: the next save carries everything."""
        self._keep()
        try:
            self.local["tip"] = self.origin.save(
                self.progress, self.local["tip"], self.local["sent"], self._keep)
        except Offline as exc:
            self._note(str(exc))
        self._keep()

    def _keep(self) -> None:
        for name, what in (("progress", self.progress), ("local", self.local)):
            draft = self.folder / f"{name}.tmp"
            draft.write_text(json.dumps(what), "utf-8")
            draft.replace(self.folder / f"{name}.json")

    def _note(self, why: str) -> None:
        failures = self.progress["failures"]
        if not failures or failures[-1]["why"] != why:
            failures.append({"at": self.env.now().isoformat(), "why": why})

    def remember(self, why: str) -> None:
        """Keep a failure for the next save: this one cannot leave the machine."""
        if self.progress is not None:
            self._note(why)
            self._keep()

    def fail(self, why: str) -> None:
        if self.progress is not None:
            self._note(why)
            try:
                self._save()
            except (Taken, OSError):
                pass

    @property
    def answers(self) -> dict[str, dict]:
        return self.progress["answers"]

    def _left(self) -> timedelta:
        return self.cal.deadline(self.session) - self.env.now()

    # -- the season, rebuilt from what is saved --

    @property
    def season(self) -> Season:
        added = self.progress["events"]
        if self._season is None or self._season[0] != len(added):
            self._season = len(added), replay([*parse(self.base.decode()), *added])
        return self._season[1]

    def _add(self, result: tuple[Season, list[Event]]) -> None:
        self.progress["events"] += result[1]
        self._season = len(self.progress["events"]), result[0]

    # -- 1. prices, settling, machines --

    def _settle(self) -> None:
        if self.progress["settled"] is not None:
            return
        prices, now = self.origin.prices(), self.env.now()
        season, opening = replay(parse(self.base.decode())), []
        if not season.books:
            season, opening = open_season(self.cal)
        try:
            season, settled = settle_for_session(
                season, self.cal, prices.bar, self.session, now, prices.splits)
        except PricesNotReady as exc:
            why = f"prices missing: {exc}"
            self._note(why)
            self._wait_for_prices(why)
        seed = COIN_SEED if self.season_name == "season-2" else f"midas-{self.season_name}-week-{{week}}"
        season, chosen = run_machines(season, self.cal, self.session, now, prices.history, seed)
        self.progress["table"] = {t: _past(prices, season, t) for t in season.closes}
        self.progress["settled"] = len(opening) + len(settled)
        self._add((season, [*opening, *settled, *chosen]))
        self._save()

    def _wait_for_prices(self, why: str) -> None:
        now, asked = self.env.now(), self.local["asked"]
        if asked is None or now - datetime.fromisoformat(asked) >= ASK_AGAIN:
            # The evening pass brings the US close of the day in progress. Anything else is
            # in the full one, which stops at the day before.
            tonight = why.startswith(f"prices missing: stocks of {now.date()}")
            try:
                self.origin.ask_prices("us close" if tonight else "everything")
            except Offline as exc:
                self._note(str(exc))
            self.local["asked"] = now.isoformat()
        if now - datetime.fromisoformat(self.local["began"]) >= PATIENCE or self._left() <= HURRY:
            raise Stop(why)
        self._save()
        raise Wait(now + COMMAND)

    # -- what the characters are told --

    def _facts(self) -> prompts.Facts:
        cut = self.progress["settled"]
        added = self.progress["events"]
        every = [*parse(self.base.decode()), *added]
        last = next((r for _, r in sorted(self.records.items(), reverse=True) if r["status"] == "played"), None)
        gains, fees = _accounts(every)
        refused = [e for e in every if last and e["kind"] == "refuse"
                   and (e["stage"], e["day"]) == ("saving", last["session"])]
        return prompts.Facts(
            cal=self.cal, session=self.session, now=self.env.now(), season=self.season,
            since=[*parse(self.base.decode())[last["ledger"]["lines"] if last else 0:], *added[:cut]],
            refused=refused, today=added[cut:], gains=gains, fees=fees, table=self.progress["table"],
            before=last["posts"] if last else [], posts=self._said(),
            notebooks={c: self._notebook(c) for c in CHARACTERS}, policy=self.env.config["real_people_policy"],
        )

    def _notebook(self, character: str) -> str:
        """Today's if it was written, else the last one."""
        today = self.answers.get(f"trade:{character}", {}).get("notebook")
        before = (r["characters"].get(character, {}).get("notebook")
                  for _, r in sorted(self.records.items(), reverse=True) if r["status"] == "played")
        return next((n for n in (today, *before) if n), "")

    def _said(self) -> list[dict]:
        """Today's posts, then the replies, in the order they were made."""
        order = self._order()
        return [self.answers[k] for kind in ("post", "reply") for c in order if (k := f"{kind}:{c}") in self.answers]

    def _order(self) -> list[str]:
        return record.speaking_order(self.records)

    # -- asking --

    def _ask(self, key: str, character: str, prompt: str, ok: Callable[[Any], bool]) -> Any:
        """A character's answer; None when it gave none; or Pending, or Wait."""
        if character in self.env.config["brains"]:
            return self._outside(key, character, prompt, ok)
        return self._subagent(key, "duel-voice", prompt, ok)

    def _paths(self, key: str, n: int) -> tuple[Path, Path]:
        """Only this program's own words are in a path, never a character's."""
        name = re.sub(r"[^a-z0-9]+", "-", key)
        return self.folder / "in" / f"{name}.txt", self.folder / "out" / f"{name}-{n}.json"

    def _read(self, path: Path, ok: Callable[[Any], bool]) -> Any:
        try:
            data = brains.parse_json(path.read_text("utf-8"))
            return data if ok(data) else None
        except (OSError, ValueError, RecursionError):
            return None

    def _subagent(self, key: str, agent: str, prompt: str, ok: Callable[[Any], bool], most: int = 2) -> Any:
        n = self.local["tries"].get(key, 0)
        if n and (data := self._read(self._paths(key, n)[1], ok)) is not None:
            return data
        if n >= most or self._left() <= HURRY:
            return None
        given, answer = self._paths(key, n + 1)
        given.parent.mkdir(exist_ok=True)
        answer.parent.mkdir(exist_ok=True)
        answer.unlink(missing_ok=True)
        given.write_text(prompt, "utf-8")
        self.local["tries"][key] = n + 1
        self._keep()
        self.dispatches.append(f"DISPATCH {agent}: Read {given} and write your answer to {answer}")
        raise Pending

    def _outside(self, key: str, character: str, prompt: str, ok: Callable[[Any], bool]) -> Any:
        n = self.local["tries"].get(key, 0)
        kept = self._paths(key, 1)[1]
        if (data := self._read(kept, ok)) is not None:
            return data
        if n >= 2 or self._left() <= HURRY:
            return None
        now = self.env.now()
        if (again := self.local["again"].get(key)) and now < datetime.fromisoformat(again):
            raise Wait(datetime.fromisoformat(again))
        if now - self.began > LATE_IN_COMMAND:
            raise Wait(now)
        until = self.began + COMMAND

        def transport(url: str, body: dict | None, seconds: int) -> tuple[int, str]:
            # A free service counts what each minute costs: it gets a pause between two calls.
            gap = next((s.get("gap_seconds", 0) for s in self.env.config["services"].values() if s["url"] == url), 0)
            last = self.local.setdefault("called", {})
            if gap and url in last:
                free = datetime.fromisoformat(last[url]) + timedelta(seconds=gap)
                self.env.sleep(max(0.0, (min(free, until) - self.env.now()).total_seconds()))
            left = int((until - self.env.now()).total_seconds())
            if left <= 0:
                return 0, "no time left"
            try:
                return self.env.transport(url, body, min(seconds, left))
            finally:
                if gap:
                    last[url] = self.env.now().isoformat()

        answer = brains.ask(character, prompt, ok, transport, self.env.sleep, self.env.config, passes=(n + 1,))
        tried = self.local.setdefault("models", {}).setdefault(key, [])
        # The service's own words are left out: they can name an account.
        tried += [{"service": a["service"], "model": a["model"], "result": _outcome(a)} for a in answer.attempts]
        self.local["tries"][key] = n + 1
        if answer.data is not None:
            kept.parent.mkdir(exist_ok=True)
            kept.write_text(json.dumps(answer.data), "utf-8")
            self.local.setdefault("by", {})[key] = {"service": answer.service, "model": answer.model}
        elif n == 0:
            self.local["again"][key] = (
                self.env.now() + timedelta(seconds=self.env.config["second_pass_after_seconds"])).isoformat()
        self._keep()
        if answer.data is None and n == 0:
            raise Wait(datetime.fromisoformat(self.local["again"][key]))
        return answer.data

    def _by(self, key: str, character: str) -> dict:
        """Which model answered, for the page."""
        if character in self.env.config["brains"]:
            by = dict(self.local.get("by", {}).get(key, {}))
            return {**by, "tried": self.local.get("models", {}).get(key, [])}
        return {"service": "claude", "model": self.env.config["claude"]["voice"]}

    def _gather(self, characters: Iterable[str], one: Callable[[str], None]) -> None:
        """Each of those who can answer at the same time. The subagents first, then the
        outside models, which this program calls itself."""
        characters = list(characters)
        for outside in (False, True):
            waiting = None
            for c in characters:
                if (c in self.env.config["brains"]) == outside:
                    try:
                        one(c)
                    except (Pending, Wait) as exc:
                        if not isinstance(waiting, Pending):
                            waiting = exc
            if waiting:
                raise waiting

    def _held(self, kind: str) -> bool:
        """Does a duel character's silence stop the session here? A run at 21:50 always
        stops: one retry is planned for this. The run of 03:50 stops only when none of the
        five answered, since the one of 10:50 may never start."""
        some = any(self.answers.get(f"{kind}:{c}", {}).get("status", "none") not in ("none", "absent")
                   for c in DUELS)
        return self._left() > (FIRST_RETRY if some else LAST_TRY)

    # -- 2. orders --

    def _trades(self) -> None:
        if self.session == self.cal.end:
            return  # nobody may order any more: nobody is asked
        silent = []

        def one(c: str) -> None:
            key = f"trade:{c}"
            if key in self.answers:
                return
            facts = self._facts()
            data = self._ask(key, c, prompts.trade(facts, c), _is_trade)
            if data is None and c in DUELS and self._held("trade"):
                silent.append(c)
                return
            self._save_trade(c, key, data, prompts.trade_facts(facts, c))

        self._gather(self._order(), one)
        if silent and self._held("trade"):
            raise Stop(f"no answer from {', '.join(CHARACTERS[c] for c in silent)}")
        for c in silent:  # asked before another one had answered
            one(c)
        if all(self.answers[f"trade:{c}"]["status"] == "absent" for c in DUELS):
            raise Stop("none of the five duel characters answered")

    def _save_trade(self, c: str, key: str, data: Any, facts: str) -> None:
        by = self._by(key, c)
        if data is None:
            # Worded without the attempts of a run that may have been another machine's.
            why = "none of its models answered" if c in self.env.config["brains"] else "it did not answer"
            orders, answer = None, {"status": "absent", "why": why, "by": by}
        else:
            known = [*figures_of(facts), *_numbers(data["orders"])]
            withheld: list[str] = []
            orders = [_clean(o, known, withheld) for o in data["orders"][:MOST_ORDERS]]
            if len(data["orders"]) > MOST_ORDERS:
                withheld.append(f"orders: only the first {MOST_ORDERS} were read")
            answer = {"status": "played", "by": by, "withheld": sorted(set(withheld))}
            for field_, most in (("private_thought", LONGEST), ("notebook", 2 * prompts.NOTEBOOK)):
                text = prompts.one_line(data[field_]) if isinstance(data.get(field_), str) else ""
                if text and (problem := plain_problem(text, known) if len(text) <= most else "too long"):
                    answer["withheld"].append(f"{field_}: {problem}")
                    text = ""
                answer[field_] = text
        now = self.env.now()
        self._add(submit(
            self.season, self.cal, c, self.session, now,
            None if orders is None else {"orders": orders}, answer.get("why", ""),
        ))
        self.answers[key] = {**answer, "at": now.isoformat()}
        self._save()

    # -- 3 and 4. posts and replies --

    def _absent(self, c: str) -> bool:
        return self.answers.get(f"trade:{c}", {}).get("status") == "absent"

    def _posts(self) -> None:
        silent = []
        for c in self._order():
            if (key := f"post:{c}") in self.answers or self._absent(c):
                continue
            facts = self._facts()
            closed = self._attacked_twice()
            data = self._ask(key, c, prompts.post(facts, c, closed), _is_text)
            if data is None:
                why = f"no post from {CHARACTERS[c]}"
                if c in DUELS and self._left() > FIRST_RETRY:
                    raise Stop(why)
                if c in DUELS and self._held("post"):
                    silent.append(CHARACTERS[c])  # another one may answer yet
                    continue
                self._note(why)
            entry = self._checked(key, c, "post", data, prompts.talk_facts(facts, c))
            if entry["status"] == "published":
                self._aim(c, entry, data, facts, closed)
            self.answers[key] = entry
            self._save()
        if silent and self._held("post"):
            raise Stop(f"no post from {', '.join(silent)}")
        if silent:
            self._posts()  # nobody is asked again: their silence is now recorded

    def _attacked_twice(self) -> list[tuple[str, str]]:
        trades = [(p["trade"]["of"], p["trade"]["ticker"]) for p in self._said() if p.get("trade")]
        return sorted({t for t in trades if trades.count(t) >= MOST_ATTACKS})

    def _aim(self, c: str, entry: dict, data: Mapping, facts: prompts.Facts, closed: list) -> None:
        """Whom a post goes after: the target it declares, and any player it names."""
        said = entry["text"].lower()
        target = _who(data.get("target"))
        entry["to"] = [o for o in CHARACTERS if o != c and (o == target or _called(o, said))]
        ticker = _ticker(data.get("ticker"))
        real = {(e["account"], _ticker(t)) for e in [*facts.today, *facts.since, *facts.refused] if "account" in e
                for t in [e.get("ticker"), *e.get("wanted", ()), _asked(e)]}
        if target != c and ticker and (target, ticker) in real:
            entry["trade"] = {"of": target, "ticker": ticker}
            if (target, ticker) in closed:
                for k in ("text", "to", "trade"):
                    del entry[k]
                entry |= {"status": "removed", "why": "a third attack on the same trade"}

    def _replies(self) -> None:
        posts = [p for p in self._said() if p["kind"] == "post" and p["status"] == "published"]

        def one(c: str) -> None:
            attacks = [p for p in posts if c in p.get("to", ())]
            if not attacks or (key := f"reply:{c}") in self.answers or self._absent(c):
                return
            facts = self._facts()
            # The others reply at the same time: nobody sees a reply of today.
            facts.posts = [p for p in facts.posts if p["kind"] == "post"]
            data = self._ask(key, c, prompts.reply(facts, c, attacks), _is_text)
            self.answers[key] = {**self._checked(key, c, "reply", data, prompts.talk_facts(facts, c)),
                                 "to": sorted({p["by"] for p in attacks})}
            self._save()

        self._gather(self._order(), one)

    def _checked(self, key: str, c: str, kind: str, data: Any, facts: str) -> dict:
        """The answer as it will be published, or the reason it will not. The words of a
        removed post are kept nowhere: the work branch is public too."""
        entry = {"by": c, "kind": kind, "lang": "fr" if c == "frenchie" else "en"}
        if data is None:
            return {**entry, "status": "none", "why": "no answer", "model": self._by(key, c)}
        text, asked = prompts.one_line(data["text"]), []
        if len(text) > LONGEST:
            return {**entry, "status": "removed", "why": "too long", "model": self._by(key, c)}
        known, policy = figures_of(facts), self.env.config["real_people_policy"]
        verdict = check_post(text, known, asked.append, policy)
        if asked:
            read = self._subagent(f"read-{key}", "duel-reader", asked[0], _is_verdict)
            verdict = check_post(text, known, lambda prompt: read, policy)
        entry["model"] = self._by(key, c)
        if not verdict.publish:
            return {**entry, "status": "removed", "why": public_reason(verdict.reasons[0])}
        return {**entry, "status": "published", "text": text}

    # -- 5. the forfeit --

    def _bios(self) -> None:
        """Every week scored whose loser still has its old biography: one on a Friday, or
        later when the Friday was lost or its winner silent."""
        done = {b["week"] for r in self.records.values() for b in r.get("bios", ()) if b["status"] != "none"}
        for score in self.season.scores:
            week, writer, loser = score["week"], score["forfeit"]["first"], score["forfeit"]["last"]
            key = f"bio:{week}"
            if week in done or key in self.answers:
                continue
            entry = {"by": writer, "kind": "bio", "status": "none", "why": "its author is absent"}
            if not self._absent(writer):
                facts = self._facts()
                data = self._ask(key, writer, prompts.bio(facts, writer, loser, week, self._bio_of(loser)), _is_text)
                if data is None:
                    why = f"no biography from {CHARACTERS[writer]}"
                    if writer in DUELS and self._left() > FIRST_RETRY:
                        raise Stop(why)
                    self._note(why)
                entry = self._checked(key, writer, "bio", data, prompts.talk_facts(facts, writer))
            self.answers[key] = {**entry, "week": week, "of": loser}
            self._save()

    def _bio_of(self, c: str) -> str:
        written = [b for _, r in sorted(self.records.items()) for b in r.get("bios", ())]
        written += [a for k, a in self.answers.items() if k.startswith("bio:")]
        mine = [b["text"] for b in written if b["of"] == c and b["status"] == "published"]
        return mine[-1] if mine else prompts.VOICES[c]["bio"]

    # -- 6. translation --

    def _texts(self) -> dict[str, tuple[str, str]]:
        """Everything to translate: id -> (into which language, the text)."""
        found = {}
        for key, a in self.answers.items():
            who = a.get("by") if isinstance(a.get("by"), str) else key.split(":")[1]
            into = "English" if who == "frenchie" else "French"
            if text := a.get("text") or a.get("private_thought"):
                found[key] = (into, text)
        for e in self.progress["events"][self.progress["settled"]:]:
            why = e.get("why") if e["kind"] == "order" else (
                e["order"].get("why") if e["kind"] == "refuse" and isinstance(e["order"], dict) else None)
            if isinstance(why, str) and why:
                found[f"order:{e['id']}"] = ("English" if e["account"] == "frenchie" else "French", why)
        return found

    def _translate(self) -> None:
        """One pass, then a second one for what the first got wrong. What still fails is
        shown as it was written, and marked."""
        texts, good, p = self._texts(), self.progress["translations"], self.progress
        while p["passes"] < 2 and (left := {i: t for i, t in texts.items() if i not in good}):
            data = self._subagent(f"translate-{p['passes'] + 1}", "duel-reader", prompts.translate(left),
                                  lambda d: any(isinstance(d.get(i), str) for i in left), most=1)
            for i, (_, original) in left.items():
                text = (data or {}).get(i)
                text = prompts.one_line(text) if isinstance(text, str) else ""
                problem = translation_problem(original, text) if text else "no answer"
                if len(text) > 2 * LONGEST:
                    problem = "too long"
                if problem:
                    p["refused"][i] = problem
                else:
                    good[i] = text
                    p["refused"].pop(i, None)
            p["passes"] += 1
            if p["passes"] == 2 and not good:
                self._note("no translation was accepted")
            self._save()

    # -- 7. publication --

    def _record(self, ledger: bytes) -> dict:
        texts, p = self._texts(), self.progress
        return {
            "season": self.season_name, "session": str(self.session), "status": "played",
            "week": self.cal.week(self.session), "order": self._order(), "runs": p["runs"],
            "failures": p["failures"], "ledger": record.fingerprint(ledger),
            "characters": {c: self.answers[k] for c in CHARACTERS if (k := f"trade:{c}") in self.answers},
            "posts": self._said(),
            "bios": [a for k, a in self.answers.items() if k.startswith("bio:")],
            "translations": {
                i: {"lang": "en" if into == "English" else "fr", "text": p["translations"][i]}
                if i in p["translations"] else {"original": True, "why": p["refused"].get(i, "no answer")}
                for i, (into, _) in texts.items()
            },
        }

    def _publish(self) -> None:
        def build() -> dict[str, bytes]:
            if self._left() <= timedelta(0):
                raise Stop("the deadline passed before it could be published")
            self._read_main()
            ledger = self.base + dump(self.progress["events"]).encode()
            mine = record.record_path(self.season_name, self.session)
            if self.origin.read(mine) is not None:
                raise Taken("the session is on main already")
            if self.progress["base"] != record.fingerprint(self.base):
                raise Stop("the ledger changed on main while this session was being played")
            return self._checked_files(ledger, {mine: record.dump(self._record(ledger))})

        self.origin.publish(build, f"chore(v2): session {self.session}")

    def _checked_files(self, ledger: bytes, told: Mapping[str, bytes]) -> dict[str, bytes]:
        """The ledger, the file of the session if any, and those of the sessions lost,
        once they agree with each other and with what is on `main`."""
        files = {record.ledger_path(self.season_name): ledger, **told}
        for s in record.lost(self.cal, self.records, self.env.now()):
            files[record.record_path(self.season_name, s)] = record.dump(
                record.missed(self.season_name, s, None))
        together = {k: record.dump(r) for k, r in self.records.items()}
        together |= {p.rsplit("/", 1)[1].removesuffix(".json"): b for p, b in files.items() if "/sessions/" in p}
        try:
            replay(parse(ledger.decode()))
            problems = record.disagreements(ledger, together)
        except LedgerError:
            problems = ["the ledger does not add up"]
        if problems:
            raise Stop(problems[0])
        return files


# --- reading answers -------------------------------------------------------------------


def _is_trade(data: Any) -> bool:
    return isinstance(data, dict) and isinstance(data.get("orders"), list)


def _is_text(data: Any) -> bool:
    text = data.get("text") if isinstance(data, dict) else None
    return isinstance(text, str) and bool(prompts.one_line(text))


def _is_verdict(data: Any) -> bool:
    return isinstance(data, dict) and data.get("verdict") in ("keep", "remove")


def _outcome(attempt: Mapping) -> str:
    if attempt["ok"]:
        return "answered"
    status = attempt["status"]
    return "busy" if status == 429 else "unreadable answer" if status == 200 else f"error {status}"


def _numbers(orders: Any) -> list[float]:
    """The numbers of an order, which its own reason may repeat. Numbers written as text
    are accepted by the engine, so here too; the text of a reason is not a source."""
    found: list[float] = []
    for o in orders:
        if isinstance(o, dict):
            for k, v in o.items():
                if prompts.one_line(k).lower() != "why" and isinstance(v, (int, float, str)) and not isinstance(v, bool):
                    try:
                        found.append(float(re.sub(r"[$,\s]", "", v) if isinstance(v, str) else v))
                    except (ValueError, OverflowError):
                        pass
    return found


def _clean(given: Any, known: list[float], withheld: list[str], depth: int = 0) -> Any:
    """An order as given. Its reason is a text, checked like one and dropped if it fails.
    Anything else a character wrote there is shown, on one line and shortened."""
    if isinstance(given, str):
        return prompts.one_line(given)[:SHORT]
    if depth > 4:
        return None
    if isinstance(given, dict):
        fields = [(prompts.one_line(k)[:SHORT], v) for k, v in list(given.items())[:MOST_ORDERS]]
        return {k: _reason(v, known, withheld) if k.lower() == "why" and v
                else _clean(v, known, withheld, depth + 1) for k, v in fields}
    if isinstance(given, list):
        return [_clean(v, known, withheld, depth + 1) for v in given[:MOST_ORDERS]]
    return given


def _reason(given: Any, known: list[float], withheld: list[str]) -> str:
    text = prompts.one_line(str(given))
    if problem := "too long" if len(text) > LONGEST else plain_problem(text, known):
        withheld.append(f"reason: {problem}")
        return ""
    return text


def _asked(e: Event) -> Any:
    """The name in a refused order, which has no ticker of its own."""
    return e["order"].get("ticker") if e["kind"] == "refuse" and isinstance(e["order"], Mapping) else None


def _ticker(given: Any) -> str | None:
    """One spelling for a name: `$nvda`, "NVIDIA" and "NVIDIA (NVDA)" are NVDA."""
    if not isinstance(given, str) or not (text := prompts.one_line(given)[:SHORT]):
        return None
    for word in (text, *re.findall(r"\(([^()]+)\)", text)):
        word = word.strip(" $#").upper()
        if found := next((t for t in (word, f"{word}-USD") if t in COMPANIES), None):
            return found
    lowered = f" {re.sub(r'[^a-z0-9&]+', ' ', text.lower())} "
    spelled = {t: re.sub(r"[^a-z0-9&]+", " ", n.lower()) for t, n in COMPANIES.items()}
    found = [t for t, n in spelled.items() if f" {n} " in lowered]
    return max(found, key=lambda t: len(spelled[t])) if found else text.strip(" $#").upper()


_CALLED = {"yolo": "yolo", "eddie": "eddie", "satoshi": "satoshi", "gold": "goldfinger",
           "sharp": "sharp shooter", "frenchie": "frenchie", "pincher": "pincher|la pince"}


def _called(character: str, lowered: str) -> bool:
    return re.search(rf"\b(?:{_CALLED[character]})\b", lowered) is not None


def _who(given: Any) -> str | None:
    """The player a post says it targets, whatever its spelling."""
    if not isinstance(given, str):
        return None
    given = given.lower()
    return next(
        (a for a, name in {**CHARACTERS, **MACHINES}.items()
         if given == a or name.lower().removeprefix("the ") in given),
        next((c for c in CHARACTERS if _called(c, given)), None),
    )


# --- numbers for the prompts ----------------------------------------------------------------


def _past(prices: Any, season: Season, ticker: str) -> dict | None:
    """The last closes of a name and its change over one and three months."""
    try:
        closes = list(prices.history(ticker, season.close_day[ticker]))
    except ValueError:
        return None
    if not closes:
        return None
    month, quarter = (30, 90) if is_crypto(ticker) else (21, 63)
    return {
        "closes": closes[-4:],
        **{k: percent(closes[-1], closes[-1 - n]) if len(closes) > n else None
           for k, n in (("month", month), ("quarter", quarter))},
    }


def _accounts(events: Iterable[Event]) -> tuple[dict[str, float], dict[str, float]]:
    """The gain of each sale, by its id, and the fees paid by each account."""
    cost: dict[tuple[str, str], tuple[float, float]] = {}  # shares, average price paid
    gains, fees = {}, {}
    for e in events:
        if e["kind"] == "split":
            for (a, t), (n, paid) in cost.items():
                if t == e["ticker"]:
                    cost[a, t] = n * e["ratio"], paid / e["ratio"]
        if e["kind"] != "fill":
            continue
        a, t = e["account"], e["ticker"]
        fees[a] = fees.get(a, 0.0) + e["fee"]
        n, paid = cost.get((a, t), (0.0, 0.0))
        if e["side"] == "BUY":
            cost[a, t] = n + e["shares"], (n * paid + e["amount"]) / (n + e["shares"])
        else:
            gains[e["id"]] = percent(e["price"], paid)
            if not e.get("partial"):
                del cost[a, t]
    return gains, fees

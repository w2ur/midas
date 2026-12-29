"""The published file of one session, beside the ledger, and what ties the two.

`v2/data/<season>/sessions/<date>.json` is written once: what each character said, who
was absent and why, the translations, or simply that the session was missed. It carries
the fingerprint of the ledger it was published with. A ledger that holds orders of a
session without its file, or a file whose ledger is not the one it names, means that
one was published without the other: season 1 lost a trade that way.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from v2.duel.calendar import Calendar, Step
from v2.duel.cast import CHARACTERS
from v2.duel.ledger import parse

Record = dict[str, Any]


def ledger_path(season: str) -> str:
    return f"v2/data/{season}/ledger.jsonl"


def record_path(season: str, session: date | str) -> str:
    return f"v2/data/{season}/sessions/{session}.json"


def dump(record: Mapping) -> bytes:
    """ASCII, like the ledger: nothing a model writes can then break the file."""
    return (json.dumps(record, indent=1, allow_nan=False) + "\n").encode()


def fingerprint(ledger: bytes) -> dict[str, Any]:
    return {"lines": ledger.count(b"\n"), "sha256": hashlib.sha256(ledger).hexdigest()}


def missed(season: str, session: date, progress: Mapping | None) -> Record:
    """The record of a session that did not take place. `progress` is what its runs left
    on the work branch, if anything."""
    mine = progress if progress and _is(progress, season, session) else None
    failures = list(mine["failures"]) if mine else []
    why = (
        failures[-1]["why"] if failures
        else "it was cut short and nothing says by what" if mine
        else "no run left a trace: the timer did not start one, the account was at its limit, "
        "or it stopped before it could save anything"
    )
    return {
        "season": season, "session": str(session), "status": "missed", "why": why,
        "runs": list(mine["runs"]) if mine else [], "failures": failures,
    }


def _is(progress: Mapping, season: str, session: date) -> bool:
    return (progress.get("season"), progress.get("session")) == (season, str(session))


def due(cal: Calendar, now: datetime) -> date | None:
    """The session that can be played at `now`: its day has closed, its deadline not
    passed."""
    return next(
        (s for s in cal.sessions if cal.complete_at(Step(s, "stocks")) <= now < cal.deadline(s)),
        None,
    )


def lost(cal: Calendar, records: Mapping[str, Record], now: datetime) -> list[date]:
    """Sessions past their deadline that no file mentions."""
    return [s for s in cal.sessions if cal.deadline(s) <= now and str(s) not in records]


def speaking_order(records: Mapping[str, Record]) -> list[str]:
    """Whoever spoke first at the last session speaks last at this one. A lost session
    does not move the order."""
    held = sum(r["status"] == "played" for r in records.values()) % len(CHARACTERS)
    names = list(CHARACTERS)
    return names[held:] + names[:held]


def disagreements(ledger: bytes, records: Mapping[str, bytes]) -> list[str]:
    """Where a season's ledger and its session files do not hold together."""
    found, played, lines = [], set(), ledger.splitlines(keepends=True)
    for day, raw in sorted(records.items()):
        try:
            record = json.loads(raw)
            if record["session"] != day or record["status"] not in ("played", "missed"):
                raise ValueError
            if record["status"] == "missed":
                continue
            told = record["ledger"]
            if fingerprint(b"".join(lines[: told["lines"]])) != told:
                found.append(f"the session of {day} was published with another ledger")
        except (ValueError, KeyError, TypeError):
            found.append(f"the file of the session of {day} is not one")
            continue
        played.add(day)
    acted = {e["day"] for e in parse(ledger.decode()) if e["kind"] == "session"}
    found += [f"the ledger holds a session of {d} and no file tells it" for d in sorted(acted - played)]
    return found

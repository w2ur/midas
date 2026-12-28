"""The season's saved events: one JSON object per line, only ever added to.

`v2/data/<season>/ledger.jsonl` is the whole record. Books, scores and pages are
rebuilt from it (`load`), never stored beside it where the two could disagree.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from v2.duel.engine import Event, LedgerError, Season, apply


def dump(events: Iterable[Event]) -> str:
    return "".join(json.dumps(e, ensure_ascii=False, allow_nan=False) + "\n" for e in events)


def parse(text: str) -> list[Event]:
    """Every event, or LedgerError. A line that cannot be read is never skipped:
    skipping one is how the same order gets filled twice."""
    if text and not text.endswith("\n"):
        raise LedgerError("the last line is cut short")
    events = []
    for n, line in enumerate(text.splitlines(), 1):
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise LedgerError(f"line {n} is not readable") from exc
    return events


def replay(events: Iterable[Event]) -> Season:
    """Rebuild the season, checking every amount, fee, balance and score on the way."""
    season = Season()
    for n, event in enumerate(events, 1):
        try:
            apply(season, event)
        except LedgerError as exc:
            raise LedgerError(f"line {n}: {exc}") from exc
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise LedgerError(f"line {n} does not fit the ones before it: {exc!r}") from exc
    return season


def load(path: Path) -> Season:
    return replay(parse(path.read_text(encoding="utf-8")) if path.exists() else [])


def append(path: Path, events: list[Event]) -> None:
    """Add `events` after what is saved, all or none.

    The whole file is replayed with them first, so events decided on an older
    copy of the season (a retry, two programs at once) are refused, not added.
    """
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    added = dump(events)
    replay(parse(before + added))
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".tmp")
    with draft.open("w", encoding="utf-8") as fh:
        fh.write(before + added)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(draft, path)

"""The season's saved events: one JSON object per line, only ever added to.

`v2/data/<season>/ledger.jsonl` is the whole record. Books, scores and pages are
rebuilt from it (`load`), never stored beside it where the two could disagree.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from v2.duel.engine import Event, LedgerError, Season, apply

#: Saving takes well under a second. Longer than this, the other program is stuck.
LOCK_SECONDS = 30.0


def dump(events: Iterable[Event]) -> str:
    """Plain ASCII: no character a model writes can then end a line or be refused
    by the file (U+2028, U+0085, half of an emoji)."""
    return "".join(json.dumps(e, allow_nan=False) + "\n" for e in events)


def parse(text: str) -> list[Event]:
    """Every event, or LedgerError. A line that cannot be read is never skipped:
    skipping one is how the same order gets filled twice."""
    if text and not text.endswith("\n"):
        raise LedgerError("the last line is cut short")
    events = []
    for n, line in enumerate(text.split("\n")[:-1], 1):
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


@contextmanager
def locked(folder: Path) -> Iterator[None]:
    """One writer at a time on this machine. The folder itself is locked, so that no
    lock file ends up among the published ones."""
    handle = os.open(folder, os.O_RDONLY)
    try:
        limit = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= limit:
                    raise LedgerError(f"another program is still saving in {folder}") from None
                time.sleep(0.02)
        yield
    finally:
        os.close(handle)  # releases the lock too


def append(path: Path, events: list[Event]) -> None:
    """Add `events` after what is saved, all or none.

    The whole file is replayed with them first, so events decided on an older
    copy of the season (a retry, two programs at once) are refused, not added.
    """
    added = dump(events)
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path.parent):
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        replay(parse(before + added))
        draft = path.with_name(path.name + ".tmp")
        with draft.open("w", encoding="utf-8") as fh:
            fh.write(before + added)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(draft, path)

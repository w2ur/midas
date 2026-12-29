#!/usr/bin/env python3
"""Looks at Season 2 from outside: did the prices arrive, did the sessions take place?

    python3 v2/watch.py [--progress progress.json] [--record]

It believes nothing a session says of itself. It reads what is on `main`, and what is not
there. One line of JSON per cause of alert, in this order, always all four:

- `prices`: a day's prices of our names have not arrived, though they should have;
- `missed`: the last session whose time has passed did not take place;
- `silent`: a character has been absent from the last two sessions;
- `mute`: the last session was played and published without a single post.

`open` says whether the cause exists now. The workflow opens, updates or closes one issue
for each. A name frozen alone is not here: `v2/frozen.py` reports it.

`--record` writes the file of each session missed. `--progress` is what its runs left on
the work branch, for the cause.

Exit 0: it looked. 2: it could not, which is never the same thing as healthy.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from v2.duel import record
    from v2.duel.brains import CONFIG
    from v2.duel.calendar import Calendar, calendar_of
    from v2.duel.cast import CHARACTERS, UNIVERSE, is_crypto
    from v2.duel.engine import MOST_ABSENT, pending_steps
    from v2.duel.ledger import load
    from v2.duel.prices import STORE, Prices
except Exception as exc:  # noqa: BLE001 - Python's own exit code would be 1
    print(f"could not run: {type(exc).__name__}", file=sys.stderr)
    sys.exit(2)

DATA = ROOT / "v2" / "data"
#: When a day's prices should be there. The US close is collected at 21:20 UTC the same
#: day; cryptocurrencies in the morning run, seen as late as 15:40 the next day.
STOCKS_BY, CRYPTO_BY = time(21, 30), time(20)


def late_prices(cal: Calendar, prices: Prices, settled: date | None, now: datetime) -> list[str]:
    """The days not settled yet whose prices should be there and are not."""
    found, day = [], settled or cal.eve - timedelta(days=1)
    while (day := day + timedelta(days=1)) <= cal.end:
        for part, due in (
            ("US stocks and funds", datetime.combine(day, STOCKS_BY, UTC) if cal.trades(day) else None),
            ("cryptocurrencies", datetime.combine(day + timedelta(days=1), CRYPTO_BY, UTC)),
        ):
            if due is None or now < due:
                continue
            names = [t for t in UNIVERSE if is_crypto(t) == (part == "cryptocurrencies")]
            absent = [t for t in names if prices.bar(t, day) is None]
            if len(absent) > max(1, MOST_ABSENT * len(names)):
                more = ", ..." if len(absent) > 8 else ""
                found.append(f"- **{day}**, {part}: {len(names) - len(absent)} of our {len(names)} arrived. "
                             f"Missing: {', '.join(absent[:8])}{more}")
    return found


def look(
    season: str, folder: Path, prices: Prices, now: datetime, progress: Mapping | None = None
) -> tuple[list[dict], dict[str, bytes]]:
    """The four causes, and the files to write for the sessions missed."""
    cal = calendar_of(season)
    records = {p.stem: json.loads(p.read_bytes()) for p in sorted((folder / "sessions").glob("*.json"))}
    new = {str(s): record.missed(season, s, progress) for s in record.lost(cal, records, now)}
    records = dict(sorted({**records, **new}.items()))
    state = load(folder / "ledger.jsonl")

    prices_late = late_prices(cal, prices, state.settled.day if state.settled else None, now)
    last = next(reversed(records.values()), None)
    lost = [r for r in records.values() if r["status"] == "missed"]
    lines = []
    # A season settled to its last day has its final score, whatever its last session was.
    if last and last["status"] == "missed" and pending_steps(state, cal):
        for r in lost[-3:]:
            lines.append(f"- **{r['session']}**: {r['why']}.")
    played = [r for r in records.values() if r["status"] == "played" and r["characters"]][-2:]
    silent = [
        f"- **{CHARACTERS[c]}**: {played[-1]['characters'][c]['why']}" for c in CHARACTERS
        if len(played) == 2 and all(r["characters"].get(c, {}).get("status") == "absent" for r in played)
    ]
    mute = []
    if held := [r for r in records.values() if r["status"] == "played"]:
        r = held[-1]
        if not any(p["status"] == "published" for p in r["posts"]):
            why = "; ".join(f["why"] for f in r["failures"][-9:]) or "every post was removed"
            mute = [f"- **{r['session']}**: {why}."]
    causes = [
        {"cause": name, "open": bool(found), "details": "\n".join(found)}
        for name, found in (("prices", prices_late), ("missed", lines), ("silent", silent),
                            ("mute", mute))
    ]
    return causes, {f"sessions/{d}.json": record.dump(r) for d, r in new.items()}


def current(seasons: list[str], now: datetime) -> str:
    """The season to look at: the last one begun, or the first."""
    begun = [s for s in seasons if datetime.combine(calendar_of(s).start, time(), UTC) <= now]
    return max(begun or seasons[:1], key=lambda s: calendar_of(s).start)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--progress", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    parser.add_argument("--store", type=Path, default=STORE, help=argparse.SUPPRESS)
    parser.add_argument("--now", type=datetime.fromisoformat, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        now = args.now or datetime.now(UTC)
        season = current(CONFIG["seasons"], now)
        progress = json.loads(args.progress.read_text("utf-8")) if args.progress else None
        causes, files = look(season, args.data / season, Prices(args.store), now, progress)
        for name, raw in files.items() if args.record else ():
            path = args.data / season / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as fh:  # never over a file already there
                fh.write(raw)
        print("\n".join(json.dumps(c) for c in causes))
        return 0
    except Exception as exc:  # noqa: BLE001 - whatever it is, nobody could look
        print(f"could not look: {exc!r}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

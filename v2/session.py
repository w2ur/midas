#!/usr/bin/env python3
"""Plays the session that is due, as far as it can, then says what to do next.

    python3 v2/session.py next

Run it again and again, as `v2/CONDUCTOR.md` says. It prints DISPATCH lines, CONTINUE,
STOP or DONE (`v2/duel/play.py`). Standard library, git and curl only. No key is ever
handled here: the cloud's proxy adds them.

Exit 0: one of the four was printed. 2: could not run.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SCRATCH = ROOT / "v2" / "run"


def main(argv: list[str]) -> int:
    if argv != ["next"]:
        print(__doc__)
        return 2
    try:
        from datetime import UTC, datetime

        from v2.duel.origin import Origin
        from v2.duel.play import Env, advance
    except Exception as exc:  # noqa: BLE001 - an old Python, or a broken checkout
        print(f"STOP: could not run: {type(exc).__name__} on Python {sys.version.split()[0]}")
        return 2
    SCRATCH.mkdir(exist_ok=True)
    env = Env(Origin(ROOT, SCRATCH), SCRATCH, lambda: datetime.now(UTC), time.sleep)
    print("\n".join(advance(env)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

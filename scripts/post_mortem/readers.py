"""Question 7: who read it. Mostly unknown, and the script says so.

Reads ``docs/post-mortem/inputs/readers.json``, the few audience figures that
could be read without new credentials, and refuses to print them without the
dates they cover. One week of visitors is not an audience measured over the
experiment: ``share_of_experiment_pct`` says how much of it the week covers.

    .venv/bin/python scripts/post_mortem/readers.py ROOT [--until 2026-12-16]

Exit 0 with the JSON, 2 when the input is missing or undated.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import mandates, record as rec  # noqa: E402

UNKNOWN = {
    "whole_history": "visits were counted from August 2026 only, and the full series was not read",
    "people_or_machines": "the counter does not separate readers from automated visits it failed to filter",
    "what_they_learned": "nobody asked them",
}


def compute(root: Path, until: str) -> dict:
    d = rec.load_json(root / "docs/post-mortem/inputs/readers.json")
    week = d["site"]
    first, last = date.fromisoformat(week["from"]), date.fromisoformat(week["to"])
    if not first < last:
        raise rec.CannotRun("the visitor week has no length")
    if first.isoformat() > until:
        raise rec.CannotRun(f"the visitor week starts after {until}")
    start = date.fromisoformat(mandates.sessions(root, until)[0])
    return {
        "until": until,
        "week_from": week["from"],
        "week_to": week["to"],
        "visitors_that_week": week["visitors"],
        "share_of_experiment_pct": round((last - first).days / (date.fromisoformat(until) - start).days * 100, 1),
        "visits_counted_since": week["tracking_since"],
        "github_stars": d["github"]["stars"],
        "github_forks": d["github"]["forks"],
        "library_stars": d["github_core"]["stars"],
        "github_read_on": d["read_on"],
        "unknown": UNKNOWN,
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

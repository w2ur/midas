"""Question 4: what broke, for how long, and who noticed.

Reads the hand-made table ``docs/post-mortem/incidents.csv`` and refuses it
unless it holds against the record. One row per incident; changelog entries that
report a decision rather than a fault are listed too, with kind ``change``, so
that no entry can be skipped in silence.

What is checked, and exits 2 when false:

- every changelog entry of METHODOLOGY.md up to the cut-off's last disclosure
  is cited by at least one row;
- each ``evidence`` text, and each ``caught_evidence`` text, is found word for
  word in the source it names: a changelog entry (``METHODOLOGY.md#anchor``), a
  commit message (``commit:sha``), a GitHub issue as saved in
  ``inputs/issues.json`` (``issue:N``) or a file of this repository
  (``file:path``);
- an incident has a class, a detector and a start date, and does not end before
  it starts;
- the weekdays without a session are exactly the ones the table claims, counted
  from the session bundles.

Classes: ``calculation`` (the arithmetic was wrong: units, currencies, price
basis), ``data`` (a price was missing, late or provisional), ``code`` (the
pipeline dropped or overwrote something), ``schedule`` (a run did not happen, or
at the wrong hour: cron, deployment, quota), ``instruction`` (an agent was told
something false), ``process`` (people and habits), ``design``.

Detectors: ``guard`` (an automatic check, acted on), ``alarm_unread`` (something
did signal it, and nobody read or acted), ``review`` (somebody went looking),
``chance`` (found while doing something else), ``post_mortem`` (found by these
scripts, after the end), ``unrecorded`` (the record does not say).

The class and the detector are judgements. Their quotes let a reader disagree.

    .venv/bin/python scripts/post_mortem/incidents.py ROOT [--until 2026-12-16]

Exit 0 with the JSON, 2 when a check fails or an input is missing.
"""

from __future__ import annotations

import csv
import re
import statistics as st
import subprocess
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import mandates, record as rec  # noqa: E402

TABLE = "docs/post-mortem/incidents.csv"
ISSUES = "docs/post-mortem/inputs/issues.json"
CLASSES = ("calculation", "data", "code", "schedule", "instruction", "process", "design")
DETECTORS = ("guard", "alarm_unread", "review", "chance", "post_mortem", "unrecorded")
ENTRY = re.compile(r'^- (?:<a id="([^"]+)"></a>)?\*\*(\d{4}-\d{2}-\d{2}(?: \([^)]*\))? — .*?)\.?(?:\*\*|\. )')


def entries(root: Path) -> dict[str, str]:
    """The changelog, by anchor; the oldest entries have none and go by their heading."""
    try:
        lines = (root / "METHODOLOGY.md").read_text(encoding="utf-8").split("\n")
    except OSError as exc:
        raise rec.CannotRun(f"cannot read METHODOLOGY.md: {exc}") from exc
    marks = [(i, m.group(1) or m.group(2)) for i, line in enumerate(lines) if (m := ENTRY.match(line))]
    if not marks:
        raise rec.CannotRun("METHODOLOGY.md has no dated changelog entry")
    ends = [i for i, _ in marks[1:]] + [len(lines)]
    return {a: _squash(" ".join(lines[i:end])) for (i, a), end in zip(marks, ends)}


def _squash(text: str) -> str:
    return " ".join(text.split())


def _source(root: Path, ref: str, changelog: dict[str, str], issues: dict[int, dict]) -> str:
    if ref.startswith("METHODOLOGY.md#"):
        anchor = ref.split("#", 1)[1]
        if anchor not in changelog:
            raise rec.CannotRun(f"no changelog entry {anchor}")
        return changelog[anchor]
    if ref.startswith("issue:"):
        n = int(ref[6:])
        if n not in issues:
            raise rec.CannotRun(f"issue {n} is not in {ISSUES}")
        i = issues[n]
        state = "open" if not i["closed"] else f"closed {i['closed']}"
        return f"{i['title']} | {state}, {i['comments']} comments | {_squash(i.get('body') or '')}"
    if ref.startswith("commit:"):
        r = subprocess.run(["git", "-C", str(root), "show", "-s", "--format=%cI %B", ref[7:]],
                           capture_output=True, text=True)
        if r.returncode:
            raise rec.CannotRun(f"{ref} is not in this repository")
        return _squash(r.stdout)
    if ref.startswith("file:"):
        path = root / ref[5:]
        if not path.is_file():
            raise rec.CannotRun(f"{ref} does not exist")
        return _squash(path.read_text(encoding="utf-8"))
    raise rec.CannotRun(f"unknown source {ref!r}")


EARLY = "2026-04-25"  # the last start date of the opening batch: nine days in


def missing_weekdays(root: Path, until: str) -> list[str]:
    have = set(mandates.sessions(root, until))
    d, last, out = date.fromisoformat(min(have)), date.fromisoformat(until), []
    while d <= last:
        if d.isoweekday() < 6 and d.isoformat() not in have:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def load(root: Path) -> list[dict]:
    try:
        with (root / TABLE).open(encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))
    except OSError as exc:
        raise rec.CannotRun(f"cannot read {TABLE}: {exc}") from exc


def check(root: Path, rows: list[dict], until: str) -> None:
    changelog = entries(root)
    issues = {i["number"]: i for i in rec.load_json(root / ISSUES)["issues"]}
    bad = []
    for r in rows:
        for quote, ref in ((r["evidence"], r["source"]), (r["caught_evidence"], r["caught_source"] or r["source"])):
            if quote and _squash(quote) not in _source(root, ref, changelog, issues):
                bad.append(f"{r['id']}: not in {ref}: {quote[:60]!r}")
        if not r["evidence"]:
            bad.append(f"{r['id']}: no evidence")
        if r["kind"] == "change":
            continue
        if r["kind"] != "incident" or r["class"] not in CLASSES or r["caught_by"] not in DETECTORS:
            bad.append(f"{r['id']}: kind, class or detector unknown")
        if r["caught_by"] not in ("unrecorded", "post_mortem") and not r["caught_evidence"]:
            bad.append(f"{r['id']}: says who caught it and quotes nothing")
        if not r["start"] or (r["end"] and r["end"] < r["start"]):
            bad.append(f"{r['id']}: dates")
    cited = {r["source"].split("#", 1)[1] for r in rows if r["source"].startswith("METHODOLOGY.md#")}
    bad += [f"changelog entry not in the table: {a}" for a in changelog if a not in cited]
    claimed = sorted(d for r in rows for d in r["sessions_lost"].split())
    if claimed != missing_weekdays(root, until):
        bad.append(f"weekdays without a session: table {claimed}, bundles {missing_weekdays(root, until)}")
    if bad:
        raise rec.CannotRun("the incident table does not hold:\n  " + "\n  ".join(bad))


def compute(root: Path, until: str) -> dict:
    rows = load(root)
    check(root, rows, until)
    incidents = [r for r in rows if r["kind"] == "incident"]

    def days(r: dict) -> int:
        return (date.fromisoformat(r["end"] or until) - date.fromisoformat(r["start"])).days + 1

    issues = rec.load_json(root / ISSUES)
    concerns = [i for i in issues["issues"] if i["title"].startswith("session concerns") and i["created"] <= until]
    unanswered = [i for i in concerns if not i["closed"] and not i["comments"]]
    by_class = Counter(r["class"] for r in incidents)
    by_detector = Counter(r["caught_by"] for r in incidents)
    known = len(incidents) - by_detector["unrecorded"]
    alive = [r for r in incidents if not r["end"]]
    return {
        "until": until,
        "changelog_entries": len(entries(root)),
        "rows": len(rows),
        "incidents": len(incidents),
        "changes": len(rows) - len(incidents),
        "by_class": {c: by_class[c] for c in CLASSES if by_class[c]},
        "by_detector": {d: by_detector[d] for d in DETECTORS if by_detector[d]},
        "detector_known": known,
        "median_days": st.median(days(r) for r in incidents),
        "present_by": EARLY,
        "present_early": sum(r["start"] <= EARLY for r in incidents),
        "within_two_weeks": sum(days(r) <= 14 for r in incidents),
        "six_weeks_or_more": sum(days(r) >= 42 for r in incidents),
        "longest": sorted(({"id": r["id"], "days": days(r)} for r in incidents), key=lambda x: -x["days"])[:5],
        "published_rows_moved": sum(int(r["rows_moved"] or 0) for r in incidents),
        "incidents_that_moved_rows": sum(bool(int(r["rows_moved"] or 0)) for r in incidents),
        "rows_moved_by_class": {c: n for c in CLASSES
                                if (n := sum(int(r["rows_moved"] or 0) for r in incidents if r["class"] == c))},
        "not_disclosed": [r["id"] for r in incidents if r["disclosed"] == "no"],
        "still_open_at_the_end": [r["id"] for r in alive],
        "sessions_lost": missing_weekdays(root, until),
        "sessions_lost_not_disclosed": sorted(
            d for r in incidents if r["disclosed"] == "no" for d in r["sessions_lost"].split()),
        "session_concerns": {"filed": len(concerns), "open_without_answer": len(unanswered),
                             "first_unanswered": min((i["created"] for i in unanswered), default=None),
                             "read_on": issues["read_on"]},
        "table": [{**{k: r[k] for k in ("id", "class", "caught_by", "start", "end", "what", "source")},
                   "days": days(r), "rows_moved": int(r["rows_moved"] or 0)} for r in incidents],
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

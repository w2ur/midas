"""Question 6: what the experiment cost, where a cost was measured at all.

Prints one JSON object:

- ``actions``: runs and minutes of GitHub Actions, from two saved API answers in
  ``docs/post-mortem/inputs/``. The amount billed is what GitHub charged; the
  gross amount is what the same minutes cost at the public rate;
- ``prompts``: the text sent to the models per session, as the session bundles
  counted it. Before 2026-09-25 the counter was broken and wrote zero, so those
  sessions are ``sessions_not_counted``, never zero. Tokens are characters
  divided by four; what the agents read and wrote by themselves is not counted;
- ``changes``: hand or assistant commits by kind, from the git history: how much
  of the work was repair;
- ``unknown``: the costs nobody measured, each with the reason.

    .venv/bin/python scripts/post_mortem/cost.py ROOT [--until 2026-12-16]

Exit 0 with the JSON; 2 when an input is missing or the clone is shallow.
"""

from __future__ import annotations

import re
import statistics as st
import subprocess
import sys
from collections import Counter
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import mandates, record as rec  # noqa: E402

INPUTS = "docs/post-mortem/inputs"
KIND = re.compile(r"^(?:\[[^\]]*\]\s*)?(fix|feat|docs|test|refactor)\b(?:\([^)]*\))?!?:", re.I)

UNKNOWN = {
    "owner_time": "never logged; commits and prompts do not measure it",
    "model_subscription": "the agents ran on a subscription shared with the owner's other work; no share was recorded",
    "cloud_run": "the backtest service ran on a billing account whose export was not read",
    "agent_reading_and_writing": "the counter covers the prompts sent, not the files, searches and answers that followed",
}


def git_changes(root: Path, first: str, until: str) -> dict:
    def git(*args: str) -> str:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
        if r.returncode:
            raise rec.CannotRun(f"git {args[0]} failed: {r.stderr.strip()}")
        return r.stdout

    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise rec.CannotRun("a shallow clone holds no history to count")
    kinds: Counter[str] = Counter()
    for line in git("log", "--no-merges", "--format=%cs\x1f%an\x1f%s").splitlines():
        day, who, subject = line.split("\x1f", 2)
        if first <= day <= until and "[bot]" not in who and (m := KIND.match(subject)):
            kinds[m.group(1).lower()] += 1
    if not kinds:
        raise rec.CannotRun(f"no commit between {first} and {until}")
    return {"by_kind": dict(kinds.most_common()), "fixes_per_feature": round(kinds["fix"] / max(kinds["feat"], 1), 1)}


def compute(root: Path, until: str) -> dict:
    minutes = rec.load_json(root / INPUTS / "actions-minutes.json")
    runs = rec.load_json(root / INPUTS / "actions-runs.json")
    items = [i for i in minutes["items"] if i["date"] <= until]
    if not items or not runs["items"]:
        raise rec.CannotRun("the saved Actions figures are empty")
    by_month: Counter[str] = Counter()
    for i in items:
        by_month[i["date"][:7]] += i["minutes"]
    outcome: Counter[str] = Counter()
    for r in runs["items"]:
        outcome[r["conclusion"]] += r["runs"]
    counted, not_counted, tokens, dispatches = 0, 0, [], []
    days = mandates.sessions(root, until)
    for day in days:
        c = rec.load_json(root / f"data/output/{day}.json").get("session_costs") or {}
        if c.get("total_dispatches"):
            counted += 1
            tokens.append(c["total_est_tokens"])
            dispatches.append(c["total_dispatches"])
        else:
            not_counted += 1
    if not counted:
        raise rec.CannotRun("no session bundle counted its prompts")
    total = sum(i["minutes"] for i in items)
    return {
        "until": until,
        "actions": {
            "runs": sum(outcome.values()),
            "failed_runs": outcome["failure"],
            "minutes": round(total),
            "hours": round(total / 60),
            "by_month": {m: round(v) for m, v in sorted(by_month.items())},
            "billed_usd": round(sum(i["net_usd"] for i in items), 2),
            "at_public_rate_usd": round(sum(i["gross_usd"] for i in items), 2),
            "read_on": minutes["read_on"],
        },
        "prompts": {
            "sessions": len(days),
            "sessions_counted": counted,
            "sessions_not_counted": not_counted,
            "median_dispatches": st.median(dispatches),
            "median_tokens_per_session": round(st.median(tokens)),
            "tokens_counted": sum(tokens),
        },
        "changes": git_changes(root, days[0], until),
        "unknown": UNKNOWN,
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

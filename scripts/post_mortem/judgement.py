"""Question 5, second half: what the reasons say, as read by people-like readers.

Every order of the ten traders and every note of the Manager up to the cut-off
was read by one of three readers (Claude Sonnet, working from a written
checklist, ``docs/post-mortem/checklist.txt``). ``decisions.csv`` holds their
answer for each decision. The Claude Opus session that wrote this script then
read a sample again; ``decisions_checked.csv`` holds its answers. The sample is
drawn here, so it cannot be chosen:

* ``random``: decisions drawn at random, every field answered before the first
  answer was opened;
* ``loss``: a random draw among those filed under a loss, field ``loss`` only,
  also answered first;
* ``conflict``: EVERY decision a reader flagged as contradicting itself or its
  facts, field ``conflict`` only. This one is not blind: being in the list says
  it was flagged. The second answer is the one counted, and ``fault`` says
  whether the agent erred or the platform had told it something false.

Both readers are language models of one family, so agreement between them is
not a human check. The script refuses to print anything unless every decision
has exactly one answer, with allowed values, and every sampled decision was
checked. Shares are the first readers' raw answers;
``agreement_on_random_sample`` says how far to trust each field.

    .venv/bin/python scripts/post_mortem/judgement.py ROOT [--until 2026-12-16] [--sample FILE]

``--sample FILE`` writes the ids to check and stops. Exit 0 with the JSON, 2
when a decision is missing, doubled or outside the checklist.
"""

from __future__ import annotations

import csv
import random
import sys
from collections import Counter
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import decisions, record as rec  # noqa: E402
from scripts.post_mortem.reasoning import wilson  # noqa: E402

FOLDER = "docs/post-mortem"
ALLOWED = {
    "ground": ("tape", "value", "news", "chain", "book", "none"),
    "exit": ("y", "n"),
    "outside": ("y", "n"),
    "loss": ("owns", "rule", "excuse", "silent", "gain", "-"),
    "conflict": ("y", "n"),
}
BLIND = ("ground", "exit", "outside", "loss")
LOSSES = ("owns", "rule", "excuse", "silent")
RANDOM_SAMPLE = 60
LOSS_SAMPLE = 30
SEED = 1216
NO_TRIGGER = "filed with no trigger"


def read_table(path: Path, key: str = "id") -> dict[str, dict]:
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError as exc:
        raise rec.CannotRun(f"cannot read {path}: {exc}") from exc
    out: dict[str, dict] = {}
    for r in rows:
        if r[key] in out:
            raise rec.CannotRun(f"{path.name}: {r[key]} appears twice")
        out[r[key]] = r
    return out


def expected_ids(root: Path, until: str) -> list[str]:
    ids = [r["order_id"].removeprefix("ord_") for r in decisions.replay(root, until)]
    notes = [b.split(" | ", 1)[0].lstrip("[") for b in decisions.manager_blocks(root, until)]
    return ids + notes


def sample(coded: dict[str, dict]) -> dict[str, list[str]]:
    rng = random.Random(SEED)
    ids = sorted(coded)
    drawn = rng.sample(ids, min(RANDOM_SAMPLE, len(ids)))
    flagged = [i for i in ids if coded[i]["conflict"] == "y"]
    lost = [i for i in ids if coded[i]["loss"] in LOSSES and i not in drawn and i not in flagged]
    return {"random": sorted(drawn), "conflict": flagged,
            "loss": sorted(rng.sample(lost, min(LOSS_SAMPLE, len(lost))))}


def _share(k: int, n: int) -> dict:
    low, high = wilson(k, n)
    return {"n": k, "of": n, "pct": round(k / n * 100, 1), "low_pct": round(low * 100, 1), "high_pct": round(high * 100, 1)}


def load(root: Path, until: str) -> dict[str, dict]:
    coded = read_table(root / FOLDER / "decisions.csv")
    want = expected_ids(root, until)
    if set(want) != set(coded):
        lost, extra = sorted(set(want) - set(coded)), sorted(set(coded) - set(want))
        raise rec.CannotRun(f"decisions.csv does not cover the record: {len(lost)} missing {lost[:3]}, {len(extra)} unknown {extra[:3]}")
    for i, r in coded.items():
        for field, values in ALLOWED.items():
            if r[field] not in values:
                raise rec.CannotRun(f"{i}: {field} is {r[field]!r}")
    return coded


def compute(root: Path, until: str) -> dict:
    coded = load(root, until)
    drawn = sample(coded)
    checked = read_table(root / FOLDER / "decisions_checked.csv")
    todo = sorted({i for ids in drawn.values() for i in ids} - checked.keys())
    if todo:
        raise rec.CannotRun(f"{len(todo)} sampled decisions were not checked, e.g. {todo[0]}")
    wanted = {"random": tuple(ALLOWED), "loss": ("loss",), "conflict": ("conflict",)}
    for why, ids in drawn.items():
        for i in ids:
            for field in wanted[why]:
                if checked[i][field] not in ALLOWED[field]:
                    raise rec.CannotRun(f"decisions_checked.csv {i}: {field} is {checked[i][field]!r}")
    for i, r in checked.items():
        if (r["conflict"] == "y") != (r["fault"] in ("agent", "platform")):
            raise rec.CannotRun(f"decisions_checked.csv {i}: a contradiction needs a fault, and only a contradiction")
    orders = {r["order_id"].removeprefix("ord_"): r for r in decisions.replay(root, until)}
    traders = {i: r for i, r in coded.items() if i in orders}
    buys = {i: r for i, r in traders.items() if orders[i]["action"] == "BUY"}
    n = len(traders)
    ground = Counter(r["ground"] for r in traders.values())
    buy_ground = Counter(r["ground"] for r in buys.values())
    losses = Counter(r["loss"] for r in traders.values() if r["loss"] in LOSSES)
    first = drawn["random"]
    agree = {}
    for field in BLIND:
        same = sum(checked[i][field] == coded[i][field] for i in first)
        agree[field] = _share(same, len(first))
    upheld = [i for i in drawn["conflict"] if checked[i]["conflict"] == "y"]
    missed = [i for i in first if coded[i]["conflict"] == "n" and checked[i]["conflict"] == "y"]
    loss_ids = drawn["loss"]
    return {
        "until": until,
        "decisions": len(coded),
        "trader_orders": n,
        "manager_notes": len(coded) - n,
        "read_twice": len(checked),
        "agreement_on_random_sample": agree,
        "ground": {g: _share(ground[g], n) for g in ALLOWED["ground"]},
        "buy_ground": {g: _share(buy_ground[g], len(buys)) for g in ALLOWED["ground"]},
        "with_exit": _share(sum(r["exit"] == "y" for r in traders.values()), n),
        "buys_with_exit": _share(sum(r["exit"] == "y" for r in buys.values()), len(buys)),
        "losses": {k: _share(losses[k], sum(losses.values())) for k in LOSSES} if losses else {},
        "loss_answers_upheld": _share(sum(checked[i]["loss"] == coded[i]["loss"] for i in loss_ids), len(loss_ids)) if loss_ids else None,
        "stops_sold_at_once": [i for i in upheld if NO_TRIGGER in checked[i]["note"]],
        "conflicts": {"by_fault": dict(Counter(checked[i]["fault"] for i in upheld)), "flagged": len(drawn["conflict"]), "upheld": len(upheld), "missed_in_random_sample": len(missed),
                      "upheld_share": _share(len(upheld), len(coded)),
                      "cases": [{"id": i, "fault": checked[i]["fault"], "why": checked[i]["note"]} for i in upheld]},
    }


def main(argv: list[str] | None = None) -> int:
    def extra(p):
        p.add_argument("--sample", type=Path, metavar="FILE")

    def go(args):
        if not args.sample:
            return compute(args.root, args.until)
        drawn = sample(load(args.root, args.until))
        args.sample.write_text("\n".join(f"{why}\t{i}" for why, ids in drawn.items() for i in ids) + "\n")
        return {why: len(ids) for why, ids in drawn.items()}

    return rec.run_cli(__doc__, go, argv, extra)


if __name__ == "__main__":
    sys.exit(main())

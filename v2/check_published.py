#!/usr/bin/env python3
"""CI gate: what Season 2 has published never changes.

    python v2/check_published.py --base <sha> --head <sha>

Between the two commits, under `v2/data/`:

- a `.jsonl` file may only grow: the old bytes must be the start of the new ones;
- any other file must stay byte for byte the same;
- none may disappear.

A `.tmp` file is a draft that a crash left behind, not something published.

At `--head`, every `ledger.jsonl` must also replay: each amount, fee, balance
and score is checked again from the saved events alone, with no price file. And it must
agree with the session files beside it (`v2/duel/record.py`): orders published without
their session, or a session without its orders, are refused.

There is no way to declare an exception: the rules say a fill price is saved
once and never recalculated. It compares two commits, so a line altered and put
back between them is not seen: the workflow runs it on each commit of a push.

Exit 0: nothing changed. 1: something did. 2: the check could not run, which is
never the same thing as healthy.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from v2.duel.engine import LedgerError  # noqa: E402
from v2.duel.ledger import parse, replay  # noqa: E402
from v2.duel.record import disagreements  # noqa: E402

PUBLISHED = "v2/data"


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=True
    ).stdout


def files_at(repo: Path, ref: str) -> dict[str, str]:
    """`{path: blob id}` of everything published at `ref`."""
    out = _git(repo, "ls-tree", "-r", "-z", "--full-tree", ref, "--", PUBLISHED)
    files = {}
    for entry in out.decode().split("\0"):
        if entry and not entry.endswith(".tmp"):
            meta, path = entry.split("\t", 1)
            files[path] = meta.split()[2]
    return files


def problems(repo: Path, base: str, head: str) -> tuple[list[str], int]:
    """What is wrong at `head`, and how many published files were compared."""
    before, after = files_at(repo, base), files_at(repo, head)
    found = []
    for path, blob in before.items():
        if path not in after:
            found.append(f"{path}: published, then removed")
        elif after[path] != blob:
            old, new = (_git(repo, "cat-file", "blob", b) for b in (blob, after[path]))
            if not path.endswith(".jsonl"):
                found.append(f"{path}: published, then changed")
            elif not new.startswith(old):
                line = next(
                    (n for n, (a, b) in enumerate(
                        zip(old.splitlines(), new.splitlines(), strict=False), 1) if a != b),
                    len(new.splitlines()) + 1,
                )
                found.append(f"{path}: line {line} was published, then changed")
    for season in sorted({"/".join(p.split("/")[:3]) for p in after if p.count("/") > 2}):
        path = f"{season}/ledger.jsonl"
        ledger = _git(repo, "cat-file", "blob", after[path]) if path in after else b""
        told = {
            p.rsplit("/", 1)[1].removesuffix(".json"): _git(repo, "cat-file", "blob", blob)
            for p, blob in after.items() if p.startswith(f"{season}/sessions/")
        }
        try:
            replay(parse(ledger.decode("utf-8")))
            found += [f"{season}: {problem}" for problem in disagreements(ledger, told)]
        except (LedgerError, UnicodeDecodeError) as exc:
            found.append(f"{path}: does not add up: {exc}")
    return found, len(before)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    try:
        found, compared = problems(args.repo, args.base, args.head)
    except (subprocess.CalledProcessError, OSError) as exc:
        detail = getattr(exc, "stderr", b"") or b""
        print(f"::error::season 2 check could not run: {exc} {detail.decode(errors='replace')}")
        return 2
    for problem in found:
        print(f"::error::{problem}")
    if found:
        return 1
    if compared:
        print(f"season 2: {compared} published file(s) unchanged, every ledger adds up.")
    else:
        print("season 2: nothing was published at the base commit, so nothing to compare.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

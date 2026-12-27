"""Run every post-mortem script and save its answer under ``docs/post-mortem/results/``.

The closing page and the written post-mortem read these files and nothing else,
so no figure is typed by hand. ``tests/test_post_mortem_results.py`` runs the
quick scripts again and fails when a saved answer no longer matches.

    .venv/bin/python scripts/post_mortem/write_results.py ROOT [--until 2026-12-16] [--only NAME ...]

Nothing is written unless every requested script can answer. Exit 0 when all
were saved, 2 when any script could not run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import (  # noqa: E402
    coinflip_paths,
    coinflip_spread,
    cost,
    euro_reference,
    incidents,
    judgement,
    mandates,
    readers,
    reasoning,
    skill,
)
from scripts.post_mortem import record as rec  # noqa: E402

SCRIPTS = {
    "skill": skill.compute,
    "coinflip_spread": lambda root, until: coinflip_spread.compute(root, until, coinflip_spread.TOSSES),
    # After coinflip_spread, whose saved figures it must end on.
    "coinflip_paths": coinflip_paths.compute,
    "euro_reference": euro_reference.compute,
    "mandates": mandates.compute,
    "incidents": incidents.compute,
    "reasoning": reasoning.compute,
    "judgement": judgement.compute,
    "cost": cost.compute,
    "readers": readers.compute,
}
FOLDER = "docs/post-mortem/results"


#: Daily series, saved on one line: indented, each would run to thousands of lines.
COMPACT = {"coinflip_paths"}


def render(result: dict, name: str = "") -> str:
    if name in COMPACT:
        return json.dumps(result, separators=(",", ":")) + "\n"
    return json.dumps(result, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", metavar="ROOT", type=Path)
    p.add_argument("--until", default=rec.DEFAULT_UNTIL)
    p.add_argument("--only", nargs="+", choices=sorted(SCRIPTS), default=sorted(SCRIPTS))
    args = p.parse_args(argv)
    done = {}
    for name in args.only:
        try:
            done[name] = render(SCRIPTS[name](args.root, args.until), name)
        except (rec.CannotRun, KeyError, TypeError, ValueError, ArithmeticError) as exc:
            print(f"{name}: {exc}; nothing was written", file=sys.stderr)
            return 2
    folder = args.root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in done.items():
        (folder / f"{name}.json").write_text(text, encoding="utf-8")
        print(folder / f"{name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Render the written post-mortem from its template and the saved answers.

``docs/post-mortem/post-mortem.template.md`` holds the words and
``docs/post-mortem/results/*.json`` the figures. A placeholder is
``{{file.path.to.key|format}}``; ``[book=world]`` picks a row of a list;
``{{#file.list}}`` ... ``{{/}}`` repeats lines for each row, inside which a bare
path reads the row and ``@file.list.key`` the row of the same book elsewhere.
Formats: a number of decimals, ``+`` for a sign, ``list``, ``count``.

    .venv/bin/python scripts/post_mortem/report.py ROOT [--check]

Exit 0 when written (or, with ``--check``, when the saved text is current), 1
when ``--check`` finds a difference, 2 when a file or a figure is missing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FOLDER = "docs/post-mortem"
BLOCK = re.compile(r"\{\{#([^}]+)\}\}\n(.*?)\{\{/\}\}\n", re.S)
FIELD = re.compile(r"\{\{([^}#/|]+)(?:\|([^}]+))?\}\}")
STEP = re.compile(r"([^.\[]+)(?:\[(\w+)=([^\]]+)\])?(?:\.|$)")


class Missing(Exception):
    """A placeholder names a figure that no saved answer holds."""


def look(tree, path: str):
    for key, field, value in STEP.findall(path):
        try:
            tree = tree[key]
        except (KeyError, TypeError) as exc:
            raise Missing(path) from exc
        if field:
            tree = next((r for r in tree if str(r[field]) == value), None)
            if tree is None:
                raise Missing(path)
    if tree is None or isinstance(tree, dict):
        raise Missing(path)
    return tree


def show(value, fmt: str | None) -> str:
    if fmt == "list":
        return ", ".join(map(str, value))
    if fmt == "count":
        return str(len(value))
    if fmt is None:
        if isinstance(value, (float, list)):
            raise Missing(f"{value!r} needs a format")
        return str(value)
    digits = int(fmt.lstrip("+"))
    text = f"{abs(value):,.{digits}f}"
    if not any(c in "123456789" for c in text):
        return text
    return ("−" if value < 0 else "+" if fmt.startswith("+") else "") + text


def render(template: str, answers: dict) -> str:
    def repeat(m: re.Match) -> str:
        def line(row: dict) -> str:
            def fill(f: re.Match) -> str:
                path = f.group(1)
                if path.startswith("@"):
                    head, key = path[1:].rsplit(".", 1)
                    return show(look(answers, f"{head}[book={row['book']}].{key}"), f.group(2))
                return show(look(row, path), f.group(2))
            return FIELD.sub(fill, m.group(2))
        return "".join(line(r) for r in look(answers, m.group(1)))

    return FIELD.sub(lambda f: show(look(answers, f.group(1)), f.group(2)), BLOCK.sub(repeat, template))


def build(root: Path) -> str:
    folder = root / FOLDER
    answers = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / "results").glob("*.json"))}
    return render((folder / "post-mortem.template.md").read_text(encoding="utf-8"), answers)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", metavar="ROOT", type=Path)
    p.add_argument("--check", action="store_true")
    args = p.parse_args(argv)
    out = args.root / FOLDER / "post-mortem.md"
    try:
        text = build(args.root)
        if args.check:
            if out.read_text(encoding="utf-8") == text:
                return 0
            print(f"{out} is not what the saved answers say", file=sys.stderr)
            return 1
    except (OSError, ValueError, Missing) as exc:
        print(f"cannot render: {exc}", file=sys.stderr)
        return 2
    out.write_text(text, encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

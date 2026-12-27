"""Question 1, drawn: the day-by-day range of the coin flips beside each book.

Runs the tosses of ``coinflip_spread.py`` again, same rules and same seeds, and
keeps every day instead of the last one: the 5th, 50th and 95th percentile of
the simulated returns, and the book's own return, in the book's currency.

**Control.** The last day must equal the percentiles already saved in
``results/coinflip_spread.json``; otherwise the script exits 2, because the
curves and the figures quoted beside them would come from two simulations.

    .venv/bin/python scripts/post_mortem/coinflip_paths.py ROOT [--until 2026-12-16] [--jobs 4]

ROOT must be the repository this script lives in, with its full git history.
Exit 0 with the JSON, 2 when it cannot run.
"""

from __future__ import annotations

import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from engine import fx as _fx  # noqa: E402
from scripts import restate_coinflip as replay  # noqa: E402
from scripts.post_mortem import coinflip_spread as cs  # noqa: E402
from scripts.post_mortem import record as rec  # noqa: E402
from scripts.post_mortem.skill import _initial_capital  # noqa: E402

SAVED = "docs/post-mortem/results/coinflip_spread.json"
JOBS = 4


@_fx.store_cache()
def book_paths(root: Path, until: str, tosses: int, book: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="midas-paths-") as tmp:
        published, dates, _, _, table, price = cs.prepare(root, book, until, replay.TreeResolver(root, Path(tmp)))
        initial = float(published[0]["portfolio_value"])
        paths = []
        for i in range(1, tosses + 1):
            path: list[float] = []
            cs.toss(f"{book}#{i}", dates, table, price, initial, path)
            paths.append(path)
    pct = (np.percentile(np.array(paths), (5, 50, 95), axis=0) / initial - 1) * 100
    capital = _initial_capital(root, book, until)
    agent = [[s["date"], round((float(s["portfolio_value"]) / capital - 1) * 100, 2)]
             for s in rec.snapshots(root, book, until)]
    low, mid, high = ([round(float(v), 2) for v in row] for row in pct)
    return {"book": book, "currency": published[0]["currency"], "dates": dates,
            "p5_pct": low, "median_pct": mid, "p95_pct": high, "agent": agent}


def compute(root: Path, until: str, jobs: int = JOBS) -> dict:
    saved = rec.load_json(root / SAVED)
    if saved["until"] != until:
        raise rec.CannotRun(f"{SAVED} stops on {saved['until']}, not {until}")
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(partial(book_paths, root, until, saved["tosses"]), rec.BOOKS))
    check(rows, saved)
    return {"until": until, "tosses": saved["tosses"], "books": rows}


def check(rows: list[dict], saved: dict) -> None:
    """The curves must end on the figures already published beside them."""
    ends = {b["book"]: b for b in saved["books"]}
    for r in rows:
        want = ends[r["book"]]
        got = {k: r[k][-1] for k in ("p5_pct", "median_pct", "p95_pct")} | {"return_pct": r["agent"][-1][1]}
        off = {k: (v, want[k]) for k, v in got.items() if abs(v - want[k]) > 0.011}
        if off:
            raise rec.CannotRun(f"{r['book']}: the curves do not end on the saved figures: {off}")


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root.resolve(), a.until, a.jobs), argv,
                       lambda p: p.add_argument("--jobs", type=int, default=JOBS, help="books run at once"))


if __name__ == "__main__":
    sys.exit(main())

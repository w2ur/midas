#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy"]
# ///
"""Re-derive the simulated power of a diversified ranked-forecast design.

A forecaster with a chosen rank-IC ranks a universe each week; its book is the
equal-weight top quintile, its benchmark the equal-weight universe. The
simulation resamples 52-week windows of weekly returns built from the committed
price store. IC = 0 is the falsifying control: the test must then fire at its
nominal 5%.

    scripts/post_mortem/design_power.py ROOT [--until 2026-12-16] [--sims 2000] [--seed 20261110]

ROOT is the midas repository root (run it on a `git archive` extract, not a
working checkout). Every ohlcv row dated after --until is ignored. The weekly
return of an ISO week is its last trading day's adj_close.

Running week: the original analysis always dropped the last ISO week. This
script keeps it when the latest observed date on or before the cut-off (across
all names) is a Friday or later. With a cut-off past a store that ends on a
Friday, it therefore keeps one more complete week than the original did, and its
figures differ from the original's. At the default cut-off (2026-12-16, a
Wednesday) the result equals the original's.

Read-only; makes no network call. Exit 0 when the figures were printed, 2 when
it could not run (an input file missing or unreadable, an empty series after
the cut-off), with the reason on stderr.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

START = "2024-09-01"
WEEKS = 52
T_CRIT = 1.675
DEFAULT_UNTIL = "2026-12-16"
DEFAULT_SIMS = 2000
DEFAULT_SEED = 20261110


class CannotRun(Exception):
    """An input is missing, unreadable or empty; the caller exits 2."""


def tickers(root: Path, name: str) -> list[str]:
    path = root / f"data/universes/{name}.json"
    try:
        raw = json.loads(path.read_text())
        return [t if isinstance(t, str) else (t.get("ticker") or t.get("symbol")) for t in raw]
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise CannotRun(f"cannot read {path}: {exc}") from exc


def weekly_matrix(root: Path, names: list[str], until: str):
    cols, kept = [], []
    per = {}
    latest = ""
    for t in names:
        p = root / f"data/market/ohlcv/{t}.jsonl"
        if not p.exists():
            continue
        wk = {}
        try:
            for line in p.read_text().splitlines():
                r = json.loads(line)
                if r["date"] < START or r["date"] > until or r.get("adj_close") in (None, 0):
                    continue
                y, w, _ = date.fromisoformat(r["date"]).isocalendar()
                wk[(y, w)] = r["adj_close"]  # last trading day of the ISO week wins
                latest = max(latest, r["date"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise CannotRun(f"cannot read {p}: {exc}") from exc
        per[t] = wk
    if not latest:
        raise CannotRun(f"no ohlcv row between {START} and {until}")
    weeks = sorted(set().union(*[set(v) for v in per.values()]))
    if date.fromisoformat(latest).isoweekday() < 5:
        weeks = weeks[:-1]  # running week; the original dropped it unconditionally (see docstring)
    if len(weeks) < WEEKS + 2:
        raise CannotRun(f"{len(weeks)} weeks up to {until}, fewer than the {WEEKS + 2} needed")
    for t, wk in per.items():
        px = np.array([wk.get(w, np.nan) for w in weeks])
        if np.isnan(px).mean() > 0.02:
            continue
        cols.append(px[1:] / px[:-1] - 1)
        kept.append(t)
    if not cols:
        raise CannotRun(f"no name with a usable weekly series up to {until}")
    R = np.array(cols).T  # weeks x names
    mu = np.nanmean(R, axis=1, keepdims=True)
    R = np.where(np.isnan(R), mu, R)
    return R, kept, weeks


def simulate(R, n_names: int, ic: float, sims: int, rng, frac: float = 0.2):
    W, N = R.shape
    ann, tstat, tic, te = [], [], [], []
    k = max(1, int(round(n_names * frac)))
    for _ in range(sims):
        s = rng.integers(0, W - WEEKS + 1)
        idx = rng.choice(N, size=n_names, replace=False) if n_names < N else np.arange(N)
        X = R[s:s + WEEKS][:, idx]
        ranks = X.argsort(axis=1).argsort(axis=1)
        z = (ranks - ranks.mean(axis=1, keepdims=True)) / ranks.std(axis=1, keepdims=True)
        score = ic * z + np.sqrt(1 - ic ** 2) * rng.standard_normal(X.shape)
        order = score.argsort(axis=1)
        top = np.take_along_axis(X, order[:, -k:], axis=1).mean(axis=1)
        ex = top - X.mean(axis=1)
        sr = score.argsort(axis=1).argsort(axis=1)
        szr = (sr - sr.mean(axis=1, keepdims=True)) / sr.std(axis=1, keepdims=True)
        ics = (szr * z).mean(axis=1)
        ann.append(ex.sum() * 100)
        te.append(ex.std(ddof=1) * np.sqrt(52) * 100)
        tstat.append(ex.mean() / ex.std(ddof=1) * np.sqrt(WEEKS))
        tic.append(ics.mean() / ics.std(ddof=1) * np.sqrt(WEEKS))
    ann, tstat, tic = map(np.array, (ann, tstat, tic))
    return ann.mean(), float(np.mean(te)), (tstat > T_CRIT).mean() * 100, (tic > T_CRIT).mean() * 100


def run(root: Path, until: str, sims: int, seed: int, out=print) -> None:
    rng = np.random.default_rng(seed)
    for uni in ("sp500", "stoxx600"):
        R, kept, weeks = weekly_matrix(root, tickers(root, uni), until)
        out(f"\n== {uni}: {len(kept)} names kept, {R.shape[0]} weekly returns {weeks[0]}..{weeks[-1]}")
        out(f"{'N':>4s} {'IC':>5s} | {'edge pp/y':>9s} {'TE pp/y':>8s} {'power(return)':>13s} {'power(IC)':>10s}")
        for n in [m for m in (100, 200, 400) if m < len(kept)] + [len(kept)]:
            for ic in (0.0, 0.01, 0.02, 0.03, 0.05):
                e, te, p1, p2 = simulate(R, n, ic, sims, rng)
                out(f"{n:4d} {ic:5.2f} | {e:9.2f} {te:8.2f} {p1:12.0f}% {p2:9.0f}%")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", metavar="ROOT", type=Path, help="midas repository root")
    p.add_argument("--until", default=DEFAULT_UNTIL, metavar="YYYY-MM-DD",
                   help=f"ignore ohlcv rows after this day (default {DEFAULT_UNTIL})")
    p.add_argument("--sims", type=int, default=DEFAULT_SIMS, help=f"simulations per cell (default {DEFAULT_SIMS})")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"random seed (default {DEFAULT_SEED})")
    args = p.parse_args(argv)
    try:
        date.fromisoformat(args.until)
    except ValueError:
        print(f"--until {args.until!r} is not a YYYY-MM-DD date", file=sys.stderr)
        return 2
    if args.sims < 2:
        print("--sims must be at least 2", file=sys.stderr)
        return 2
    lines: list[str] = []
    try:
        run(args.root, args.until, args.sims, args.seed, lines.append)
    except CannotRun as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (KeyError, TypeError, ValueError) as exc:
        print(f"unexpected value in the inputs up to {args.until}: {exc!r}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

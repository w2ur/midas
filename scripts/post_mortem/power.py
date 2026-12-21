#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Re-derive the preliminary power analysis over the published Midas record.

Reads, for each of the ten books, the portfolio snapshots, the benchmark and
coin-flip baseline series, the trades and the leaderboard, then prints the
tracking error, the minimum detectable edge and the years needed to detect the
pre-registered 5 pp/year edge, per book and pooled.

    scripts/post_mortem/power.py ROOT [--until 2026-12-16]

ROOT is the midas repository root (run it on a `git archive` extract, not a
working checkout). Every dated row after --until is ignored: snapshots,
benchmark and coin-flip series, and trades. The leaderboard carries no dated
rows (it is the state at ROOT), so its `board` column is not cut.

Read-only; makes no network call. Exit 0 when the figures were printed, 2 when
it could not run (an input file missing or unreadable, an empty series after
the cut-off), with the reason on stderr.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import sys
from datetime import date
from pathlib import Path

BOOKS = ["steady-eddie-eur", "steady-eddie-usd", "sharp-shooter-eur", "sharp-shooter-usd",
         "yolo-sapiens-eur", "yolo-sapiens-usd", "world", "goldfinger", "satoshi", "monsieur-forex"]
Z_SIG, Z_POW = 1.645, 0.842  # 95% one-sided, 80% power
EDGE = 5.0  # pp per year, the pre-registered threshold
BLOCK = 5   # sessions per block (~1 week)
DEFAULT_UNTIL = "2026-12-16"


class CannotRun(Exception):
    """An input is missing, unreadable or empty; the caller exits 2."""


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CannotRun(f"cannot read {path}: {exc}") from exc


def series(path: Path, until: str) -> dict[str, float]:
    try:
        return {r["date"]: r["portfolio_value"] for r in _load(path) if r["date"] <= until}
    except (KeyError, TypeError) as exc:
        raise CannotRun(f"unexpected shape in {path}: {exc!r}") from exc


def block_returns(values: list[float], k: int) -> list[float]:
    return [values[i] / values[i - k] - 1 for i in range(k, len(values), k)]


def _book_row(root: Path, b: str, until: str, board: dict):
    snap = series(root / f"data/portfolios/{b}/snapshots.json", until)
    bench = series(root / f"data/baselines/{b}/benchmark.json", until)
    coin = series(root / f"data/baselines/{b}/coinflip.json", until)
    dates = [d for d in sorted(snap) if d in bench and d in coin]
    if len(dates) <= 2 * BLOCK:
        raise CannotRun(f"{b}: {len(dates)} common dated rows up to {until}, too few")
    years = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days / 365.25
    V, B, C = ([s[d] for d in dates] for s in (snap, bench, coin))
    per_year_d = (len(dates) - 1) / years
    da = [(V[i] / V[i - 1] - 1) - (B[i] / B[i - 1] - 1) for i in range(1, len(V))]
    wv, wb, wc = (block_returns(x, BLOCK) for x in (V, B, C))
    wa = [x - y for x, y in zip(wv, wb)]
    wca = [x - y for x, y in zip(wc, wb)]
    per_year_w = len(wa) / years
    te_d = st.stdev(da) * math.sqrt(per_year_d) * 100
    te_w = st.stdev(wa) * math.sqrt(per_year_w) * 100
    te_coin = st.stdev(wca) * math.sqrt(per_year_w) * 100
    cum_active = (V[-1] / V[0] - B[-1] / B[0]) * 100
    trades_path = root / f"data/portfolios/{b}/trades.json"
    try:
        fills = sum(1 for t in _load(trades_path) if t["timestamp"][:10] <= until)
    except (KeyError, TypeError) as exc:
        raise CannotRun(f"unexpected shape in {trades_path}: {exc!r}") from exc
    if b not in board:
        raise CannotRun(f"{b}: absent from the leaderboard")
    try:
        vs_bench = float(board[b]["vs_benchmark_pp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CannotRun(f"unexpected shape in the leaderboard row of {b}: {exc!r}") from exc
    row = (b, len(dates), fills, te_d, te_w, te_coin, cum_active, vs_bench,
           dates[0], dates[-1], years)
    return row, wa


def _pooled(rows, weekly_active, names, label, out):
    n = min(len(weekly_active[b]) for b in names)
    mean_series = [st.mean(weekly_active[b][i] for b in names) for i in range(n)]
    years = rows[0][10]
    te_pool = st.stdev(mean_series) * math.sqrt(n / years) * 100
    cors = []
    for i, a in enumerate(names):
        for c in names[i + 1:]:
            cors.append(st.correlation(weekly_active[a][:n], weekly_active[c][:n]))
    rho = st.mean(cors)
    te_bar = math.sqrt(st.mean((st.stdev(weekly_active[b]) ** 2) for b in names) * n / years) * 100
    z = Z_SIG + Z_POW
    out(f"\n[{label}] N={len(names)} blocks={n} mean pairwise rho={rho:+.2f} (min {min(cors):+.2f}, max {max(cors):+.2f})")
    out(f"  rms single-book TE = {te_bar:.1f} pp/y ; TE of the equal-weight desk mean = {te_pool:.1f} pp/y")
    out(f"  desk-mean MDE at 12 months: {Z_SIG*te_pool:.1f} pp (50% power), {z*te_pool:.1f} pp (80% power)")
    out(f"  years for the desk mean to detect {EDGE} pp/y at 80% power: {(z*te_pool/EDGE)**2:.1f}")
    for zz, lab in ((Z_SIG, "50%"), (z, "80%")):
        target = (EDGE / zz) ** 2 / te_bar ** 2  # needed var ratio
        if target <= rho:
            floor = zz * te_bar * math.sqrt(max(rho, 0))
            out(f"  N for {EDGE} pp in 12 months at {lab} power: unreachable (correlation floor = {floor:.1f} pp at N=inf)")
        else:
            out(f"  N for {EDGE} pp in 12 months at {lab} power: {math.ceil((1 - rho) / (target - rho))} books (rho held at {rho:+.2f})")
        out(f"     ... if books were independent (rho=0): {math.ceil((zz * te_bar / EDGE) ** 2)} books")


def run(root: Path, until: str, out=print) -> None:
    board_doc = _load(root / "data/leaderboard/current.json")
    try:
        board = {r["agent"]: r for r in board_doc["rows"]}
    except (KeyError, TypeError) as exc:
        raise CannotRun(f"unexpected shape in the leaderboard: {exc!r}") from exc
    rows, weekly_active = [], {}
    for b in BOOKS:
        row, wa = _book_row(root, b, until, board)
        rows.append(row)
        weekly_active[b] = wa
    out(f"window {rows[0][8]} -> {rows[0][9]}  ({rows[0][10]:.3f} y), block = {BLOCK} sessions")
    out(f"{'book':20s} {'sess':>4s} {'fills':>5s} {'TE_d':>6s} {'TE_w':>6s} {'TEcoin':>6s} {'act_pp':>7s} {'board':>7s} | {'MDE50':>6s} {'MDE80':>6s} {'yrs@5pp':>8s}")
    for b, n, fills, te_d, te_w, te_c, cum, brd, *_ in rows:
        mde50, mde80 = Z_SIG * te_w, (Z_SIG + Z_POW) * te_w
        yrs = ((Z_SIG + Z_POW) * te_w / EDGE) ** 2
        out(f"{b:20s} {n:4d} {fills:5d} {te_d:6.1f} {te_w:6.1f} {te_c:6.1f} {cum:7.2f} {brd:7.2f} | {mde50:6.1f} {mde80:6.1f} {yrs:8.1f}")
    _pooled(rows, weekly_active, BOOKS, "all ten", out)
    _pooled(rows, weekly_active, [b for b in BOOKS if b != "monsieur-forex"], "nine, without forex", out)
    _pooled(rows, weekly_active, [b for b in BOOKS if b not in ("monsieur-forex", "satoshi", "goldfinger")],
            "seven equity books", out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", metavar="ROOT", type=Path, help="midas repository root")
    p.add_argument("--until", default=DEFAULT_UNTIL, metavar="YYYY-MM-DD",
                   help=f"ignore dated rows after this day (default {DEFAULT_UNTIL})")
    args = p.parse_args(argv)
    try:
        date.fromisoformat(args.until)
    except ValueError:
        print(f"--until {args.until!r} is not a YYYY-MM-DD date", file=sys.stderr)
        return 2
    lines: list[str] = []
    try:
        run(args.root, args.until, lines.append)
    except CannotRun as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (st.StatisticsError, ZeroDivisionError, KeyError, TypeError, ValueError) as exc:
        print(f"cannot compute from the inputs up to {args.until}: {exc!r}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())

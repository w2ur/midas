"""Is the desk's "MSCI World, valued in euros" in euros?

The series ``data/baselines/global/msci_world.json`` carries ``currency: EUR``
and prices the euro books' global reference from ``URTH``, a fund quoted in
dollars. This script answers three questions from the committed files:

- does the series move with URTH's raw dollar close, or with that close
  converted at ``EURUSD=X``? ``tracks`` says which, by the largest gap in points;
- what is its return over the Gate C window as published and in euros;
- what does Gate C's exposure sum (``scripts/gate_c_outcome.exposure_leg``, the
  very function the published entry used) give on each version.

    .venv/bin/python scripts/post_mortem/euro_reference.py ROOT [--until 2026-12-16]

Exit 0 with the JSON; 2 when an input is missing, or when the series follows
neither version within ``MAX_GAP_PP``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.gate_c_outcome import MissingInput, exposure_leg  # noqa: E402
from scripts.post_mortem import record as rec  # noqa: E402

FUND = "URTH"
START = "2026-06-16"
MAX_GAP_PP = 3.0  # stored closes are sometimes revised after a row is written


def compute(root: Path, until: str, start: str = START) -> dict:
    series = {s["date"]: float(s["portfolio_value"])
              for s in rec.load_json(root / "data/baselines/global/msci_world.json") if s["date"] <= until}
    if not series:
        raise rec.CannotRun("the global reference series is empty")
    if rec.ticker_currency(root, FUND) != "USD":
        raise rec.CannotRun(f"{FUND} is not quoted in dollars")
    fund = rec.closes(root, FUND, until)
    eurusd = rec.closes(root, "EURUSD=X", until)
    first = min(series)
    rate = {d: rec.last_on_or_before(eurusd, d) for d in series}
    raw = {d: rec.last_on_or_before(fund, d) for d in series}
    dollars = {d: raw[d] / raw[first] for d in series}
    euros = {d: raw[d] / rate[d] / (raw[first] / rate[first]) for d in series}
    level = {d: v / series[first] for d, v in series.items()}
    gap = lambda other: max(abs(level[d] - other[d]) for d in series) * 100  # noqa: E731
    gaps = {"dollars": gap(dollars), "euros": gap(euros)}
    tracks = min(gaps, key=gaps.get)
    if gaps[tracks] > MAX_GAP_PP:
        raise rec.CannotRun(f"the series follows neither version: {gaps}")
    converted = {d: v * rate[first] / rate[d] for d, v in series.items()} if tracks == "dollars" else dict(series)
    manager = rec.snapshots(root, "the-manager", until)
    baseline = rec.snapshots(root, "baseline-manager", until)
    try:
        as_published = exposure_leg(manager, baseline, series, start, until)
        in_euros = exposure_leg(manager, baseline, converted, start, until)
    except MissingInput as exc:
        raise rec.CannotRun(str(exc)) from exc
    value = lambda snaps, d: next(float(s["portfolio_value"]) for s in snaps if s["date"] == d)  # noqa: E731
    try:
        gap_pp = sum(sign * (value(s, until) / value(s, start) - 1) for sign, s in ((1, manager), (-1, baseline))) * 100
    except StopIteration:
        raise rec.CannotRun(f"no snapshot dated {start} or {until}") from None
    return {
        "until": until,
        "start": start,
        "tracks": tracks,
        "largest_gap_pp": {k: round(v, 2) for k, v in gaps.items()},
        "since_april_as_published_pct": round((level[max(series)] - 1) * 100, 2),
        "since_april_in_euros_pct": round((converted[max(series)] / converted[first] - 1) * 100, 2),
        "manager_minus_baseline_pp": round(gap_pp, 2),
        "window_as_published": {k: as_published[k] for k in ("market_return_pct", "intervals", "exposure_leg_pp")},
        "window_in_euros": {k: in_euros[k] for k in ("market_return_pct", "intervals", "exposure_leg_pp")},
    }


def main(argv: list[str] | None = None) -> int:
    return rec.run_cli(__doc__, lambda a: compute(a.root, a.until), argv)


if __name__ == "__main__":
    sys.exit(main())

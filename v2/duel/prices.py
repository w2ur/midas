"""Reads the price files that Season 1 left running. Never writes to them.

Only the `close` is read as a close: `adj_close` counts dividends, which the rules
leave out.
"""

from __future__ import annotations

import json
import math
from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

from v2.duel.cast import UNIVERSE, is_crypto

Splits = Mapping[date, Mapping[str, float]]
#: Every share split known, past or announced: {"2027-02-10": {"NVDA": 10}}, ten new
#: shares for one old, from that day's opening. Kept by hand.
SPLITS = Path(__file__).resolve().parents[1] / "splits.json"
STORE = Path(__file__).resolve().parents[2] / "data" / "market" / "ohlcv"


def known_splits(path: Path = SPLITS) -> dict[date, dict[str, float]]:
    """The splits file, or ValueError: a split we cannot read is not a split that
    does not exist."""
    splits: dict[date, dict[str, float]] = {}
    for day, names in json.loads(path.read_text("utf-8")).items():
        for ticker, ratio in names.items():
            if ticker not in UNIVERSE or is_crypto(ticker):
                raise ValueError(f"{path.name}: {ticker} is not one of our stocks")
            if type(ratio) not in (int, float) or not 0.001 <= ratio <= 1000 or ratio == 1:
                raise ValueError(f"{path.name}: {ratio} is not a split of {ticker}")
            splits.setdefault(date.fromisoformat(day), {})[ticker] = float(ratio)
    return splits


class _Series:
    def __init__(self, path: Path) -> None:
        self.path = path

    @cached_property
    def rows(self) -> dict[str, dict]:
        with self.path.open(encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        return {r["date"]: r for r in sorted(rows, key=lambda r: r["date"])}


class Prices:
    """`bar(ticker, day)` and `history(ticker, day)`, as the engine expects them."""

    def __init__(self, store: Path = STORE, splits: Splits | None = None) -> None:
        self.store = store
        self.splits = splits or {}
        self._series: dict[str, _Series] = {}

    def _rows(self, ticker: str) -> dict[str, dict]:
        series = self._series.setdefault(ticker, _Series(self.store / f"{ticker}.jsonl"))
        try:
            return series.rows
        except FileNotFoundError:
            return {}

    @cached_property
    def _trading_days(self) -> list[str]:
        """The days when at least half of our stocks that already had prices have one."""
        files = [sorted(self._closes(t)) for t in UNIVERSE if not is_crypto(t)]
        starts = sorted(days[0] for days in files if days)
        seen = Counter(d for days in files for d in days)
        return sorted(d for d, n in seen.items() if 2 * n >= bisect_right(starts, d))

    def _closes(self, ticker: str) -> dict[str, float]:
        return {
            d: float(r["close"]) for d, r in self._rows(ticker).items()
            if r.get("close") and math.isfinite(r["close"])
        }

    def bar(self, ticker: str, day: date) -> dict | None:
        return self._rows(ticker).get(day.isoformat())

    def history(self, ticker: str, day: date) -> list[float]:
        """One close per trading day up to `day` included, oldest first, all in the
        unit of the last one.

        A day the file skips repeats the close before it: otherwise "21 trading days
        ago" would silently be 22, and an average of 200 days would reach further.
        """
        closes = {d: c for d, c in self._closes(ticker).items() if d <= day.isoformat()}
        if not closes:
            return []
        first, last = min(closes), max(closes)
        if is_crypto(ticker):
            span = (date.fromisoformat(last) - date.fromisoformat(first)).days
            days = [str(date.fromisoformat(first) + timedelta(n)) for n in range(span + 1)]
        else:
            days = [d for d in self._trading_days if first <= d <= last]
        whole, close = {}, closes[first]
        for d in sorted({*days, *closes}):
            whole[d] = close = closes.get(d, close)
        return self._one_unit(ticker, whole)

    def _one_unit(self, ticker: str, closes: dict[str, float]) -> list[float]:
        """Around a split the file can hold both units side by side for a few days.
        Divide the older closes, where a step near that day looks more like the split
        than like no split at all."""
        days, values = list(closes), list(closes.values())
        for split in sorted(self.splits):
            if not (ratio := self.splits[split].get(ticker)):
                continue
            near = [
                n for n in range(1, len(days))
                if abs((date.fromisoformat(days[n]) - split).days) <= 10
            ]
            step = min(near, default=None, key=lambda n: abs(math.log(values[n - 1] / values[n] / ratio)))
            if step and abs(math.log(values[step - 1] / values[step] / ratio)) < abs(math.log(ratio)) / 2:
                values = [v / ratio for v in values[:step]] + values[step:]
        return values

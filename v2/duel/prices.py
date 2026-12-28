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

from v2.duel.calendar import SEASON_2
from v2.duel.cast import UNIVERSE, is_crypto

Splits = Mapping[date, Mapping[str, float]]
#: Every share split known, past or announced: {"2027-02-10": {"NVDA": 10}}, ten new
#: shares for one old, from that day's opening. Kept by hand. A split already counted
#: that did not happen is cancelled by its inverse on the next trading day (0.1 for 10),
#: never by taking its line out.
SPLITS = Path(__file__).resolve().parents[1] / "splits.json"
STORE = Path(__file__).resolve().parents[2] / "data" / "market" / "ohlcv"


def _no_repeat(pairs: list[tuple[str, object]]) -> dict:
    """JSON keeps the last of two equal keys, and says nothing of the first."""
    if len(found := dict(pairs)) != len(pairs):
        raise ValueError(f"the same key is written twice among {[k for k, _ in pairs]}")
    return found


def known_splits(path: Path = SPLITS) -> dict[date, dict[str, float]]:
    """The splits file, or ValueError: a split we cannot read is not a split that
    does not exist."""
    splits: dict[date, dict[str, float]] = {}
    for day, names in json.loads(path.read_text("utf-8"), object_pairs_hook=_no_repeat).items():
        if not SEASON_2.trades(date.fromisoformat(day)):
            raise ValueError(f"{path.name}: the market is closed on {day}")
        for ticker, ratio in names.items():
            if ticker not in UNIVERSE or is_crypto(ticker):
                raise ValueError(f"{path.name}: {ticker} is not one of our stocks")
            if type(ratio) not in (int, float) or not 0.001 <= ratio <= 1000 or ratio == 1:
                raise ValueError(f"{path.name}: {ratio} is not a split of {ticker}")
            splits.setdefault(date.fromisoformat(day), {})[ticker] = float(ratio)
    return splits


def _row(line: bytes) -> dict | None:
    """One day's row, or None when it cannot be read or a price is not a number."""
    try:
        row = json.loads(line)
        date.fromisoformat(row["date"])
        numbers = all(type(row[k]) in (int, float) for k in ("open", "high", "low", "close"))
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return row if numbers else None


class _Series:
    """One name's file. What cannot be read in it is a price that is missing: the
    name is frozen, and the others go on. `unreadable` counts those lines."""

    def __init__(self, path: Path) -> None:
        self.unreadable, rows = 0, []
        try:
            lines = path.read_bytes().split(b"\n")
        except FileNotFoundError:
            lines = []
        except OSError:
            self.unreadable, lines = 1, []
        for line in lines:
            if line.strip():
                if row := _row(line):
                    rows.append(row)
                else:
                    self.unreadable += 1
        self.rows = {r["date"]: r for r in sorted(rows, key=lambda r: r["date"])}


class Prices:
    """`bar(ticker, day)` and `history(ticker, day)`, as the engine expects them."""

    def __init__(self, store: Path = STORE, splits: Splits | None = None) -> None:
        self.store = store
        self.splits = splits or {}
        self._series: dict[str, _Series] = {}

    def _file(self, ticker: str) -> _Series:
        if ticker not in self._series:
            self._series[ticker] = _Series(self.store / f"{ticker}.jsonl")
        return self._series[ticker]

    def _rows(self, ticker: str) -> dict[str, dict]:
        return self._file(ticker).rows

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
            if math.isfinite(r["close"]) and r["close"] > 0
        }

    def bar(self, ticker: str, day: date) -> dict | None:
        return self._rows(ticker).get(day.isoformat())

    def history(self, ticker: str, day: date) -> list[float]:
        """One close per trading day up to `day` included, oldest first, all in the
        unit of the last one.

        A day the file skips repeats the close before it: otherwise "21 trading days
        ago" would silently be 22, and an average of 200 days would reach further.
        A damaged file is refused: a machine must not choose from what is left of it.
        """
        if lost := self._file(ticker).unreadable:
            raise ValueError(f"{lost} line(s) of {ticker}'s file cannot be read")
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
        than like no split at all.

        Known limit: when the file is already divided from end to end, a real move of
        about the split's size within ten days of it is taken for the split, and
        invents a rise or hides a fall in Momentum-3's choice."""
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

"""Reads the price files that Season 1 left running. Never writes to them."""

from __future__ import annotations

import json
import math
from datetime import date
from functools import cached_property
from pathlib import Path

STORE = Path(__file__).resolve().parents[2] / "data" / "market" / "ohlcv"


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

    def __init__(self, store: Path = STORE) -> None:
        self.store = store
        self._series: dict[str, _Series] = {}

    def _rows(self, ticker: str) -> dict[str, dict]:
        series = self._series.setdefault(ticker, _Series(self.store / f"{ticker}.jsonl"))
        try:
            return series.rows
        except FileNotFoundError:
            return {}

    def bar(self, ticker: str, day: date) -> dict | None:
        return self._rows(ticker).get(day.isoformat())

    def history(self, ticker: str, day: date) -> list[float]:
        """Closes up to `day` included, oldest first. Days without one are absent."""
        return [
            float(r["close"])
            for d, r in self._rows(ticker).items()
            if d <= day.isoformat() and r.get("close") and math.isfinite(r["close"])
        ]

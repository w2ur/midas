"""Read the committed Midas record up to a cut-off, for the post-mortem scripts.

Every reader here takes the repository root and ``until`` (the post-mortem's
pre-registered cut-off, 2026-12-16) and drops any later row, so a figure cannot
depend on the tail of the experiment. A missing, unreadable or empty input
raises ``CannotRun``; ``run_cli`` turns that into exit code 2 with the reason on
stderr and nothing on stdout.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import yaml

from scripts.post_mortem.power import BLOCK, BOOKS, Z_POW, Z_SIG, CannotRun, block_returns

DEFAULT_UNTIL = "2026-12-16"
MODEL_MOVE = "2026-09-23"
WEB_SEARCH = "2026-10-12"
SPLITS = (MODEL_MOVE, WEB_SEARCH)
Z_80 = Z_SIG + Z_POW  # 95% one-sided, 80% power, as in power.py

__all__ = [
    "BLOCK", "BOOKS", "CannotRun", "DEFAULT_UNTIL", "MODEL_MOVE", "SPLITS", "WEB_SEARCH", "Z_80",
    "benchmark_in_book_currency", "block_returns", "closes", "fills", "jsonl_rows", "last_on_or_before",
    "load_json", "loss_free_float", "orders", "roster", "run_cli", "series", "snapshots", "ticker_currency",
]


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CannotRun(f"cannot read {path}: {exc}") from exc


def roster(root: Path) -> dict:
    path = root / "roster.yaml"
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        return doc["agents"]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise CannotRun(f"cannot read {path}: {exc!r}") from exc


def _rows(path: Path, until: str) -> list[dict]:
    doc = load_json(path)
    try:
        rows = sorted((r for r in doc if r["date"] <= until), key=lambda r: r["date"])
    except (KeyError, TypeError) as exc:
        raise CannotRun(f"unexpected shape in {path}: {exc!r}") from exc
    if not rows:
        raise CannotRun(f"{path}: no row up to {until}")
    return rows


def snapshots(root: Path, book: str, until: str) -> list[dict]:
    return _rows(root / f"data/portfolios/{book}/snapshots.json", until)


def series(root: Path, book: str, kind: str, until: str) -> dict[str, float]:
    return {r["date"]: float(r["portfolio_value"]) for r in _rows(root / f"data/baselines/{book}/{kind}.json", until)}


def closes(root: Path, ticker: str, until: str) -> dict[str, float]:
    path = root / f"data/market/ohlcv/{ticker}.jsonl"
    out: dict[str, float] = {}
    for r in jsonl_rows(path):
        if r["date"] <= until and r.get("close"):
            out[r["date"]] = float(r["close"])
    if not out:
        raise CannotRun(f"{path}: no close up to {until}")
    return out


def last_on_or_before(prices: dict[str, float], day: str) -> float:
    older = [d for d in prices if d <= day]
    if not older:
        raise CannotRun(f"no price on or before {day}")
    return prices[max(older)]


def ticker_currency(root: Path, ticker: str) -> str:
    """The ISO currency the store holds a ticker's prices in."""
    entry = load_json(root / "data/tickers.json").get(ticker) or {}
    ccy = entry.get("currency")
    if not ccy:
        raise CannotRun(f"{ticker}: no currency in data/tickers.json")
    # "GBp" is a unit: the store already holds pounds. Left as is, it asks for a
    # file "GBpUSD=X" that only a case-insensitive disk finds.
    return ccy.upper()


def benchmark_in_book_currency(root: Path, book: str, until: str) -> tuple[dict[str, float], str | None]:
    """The benchmark series restated in the book's own currency.

    The published series is the instrument's close over its base close, never
    converted (METHODOLOGY ``#controls-restated-2026-10-09``). For a euro book
    measured against a dollar-quoted fund that leaves the euro/dollar move
    inside the comparison. Returns the converted series and the instrument's
    quote currency, or the published series and None when no conversion is due.
    """
    spec = roster(root).get(book) or {}
    try:
        ticker, home = spec["benchmark"]["ticker"], spec["home_currency"]
    except (KeyError, TypeError) as exc:
        raise CannotRun(f"{book}: no benchmark in roster.yaml ({exc!r})") from exc
    published = series(root, book, "benchmark", until)
    if ticker == "EUR_CASH_FLAT":
        return published, None
    quoted = ticker_currency(root, ticker)
    if quoted == home:
        return published, None
    if (home, quoted) != ("EUR", "USD"):
        raise CannotRun(f"{book}: no conversion rule for {quoted} into {home}")
    eurusd = closes(root, "EURUSD=X", until)
    base = last_on_or_before(eurusd, min(published))
    return {d: v * base / last_on_or_before(eurusd, d) for d, v in published.items()}, quoted


def jsonl_rows(path: Path) -> Iterator[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CannotRun(f"cannot read {path}: {exc}") from exc
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise CannotRun(f"{path}:{n}: {exc}") from exc
        if not isinstance(row, dict):
            raise CannotRun(f"{path}:{n}: not an object")
        yield row


def _dated_files(root: Path, channel: str, until: str) -> list[Path]:
    folder = root / "data/orders" / channel
    files = sorted(p for p in folder.glob("*.json*") if p.stem <= until)
    if not files:
        raise CannotRun(f"{folder}: no file up to {until}")
    return files


def orders(root: Path, until: str, channel: str = "outbox") -> dict[str, dict]:
    """Every authored order up to ``until``, by order id, with its file date as ``day``."""
    out: dict[str, dict] = {}
    for path in _dated_files(root, channel, until):
        for r in jsonl_rows(path):
            if "order_id" not in r or "agent_id" not in r:
                raise CannotRun(f"{path}: a row has no order_id or agent_id")
            out[r["order_id"]] = {**r, "day": path.stem}
    return out


def fills(root: Path, until: str, channel: str = "inbox") -> list[dict]:
    """Every filled broker row whose fill clock (``ts_filled``) is on or before ``until``.

    The inbox is the fill clock. A trade's ``timestamp`` in ``trades.json`` is
    the moment its order was written, which for a conditional order can be
    weeks earlier.
    """
    out = []
    for path in _dated_files(root, channel, until):
        for r in jsonl_rows(path):
            if r.get("status") == "filled" and (r.get("ts_filled") or path.stem)[:10] <= until:
                out.append({**r, "file_day": path.stem})
    return out


def is_weekday(day: str) -> bool:
    return date.fromisoformat(day).isoweekday() < 6


def years_between(first: str, last: str) -> float:
    return (date.fromisoformat(last) - date.fromisoformat(first)).days / 365.25


def loss_free_float(x: float, digits: int = 4) -> float:
    return round(float(x), digits)


def run_cli(doc: str, compute: Callable[[argparse.Namespace], dict], argv: list[str] | None = None,
            extra: Callable[[argparse.ArgumentParser], None] | None = None) -> int:
    """Shared command line: ROOT, --until, JSON on stdout, exit 2 when it cannot run."""
    p = argparse.ArgumentParser(description=doc.split("\n\n")[0])
    p.add_argument("root", metavar="ROOT", type=Path, help="midas repository root")
    p.add_argument("--until", default=DEFAULT_UNTIL, metavar="YYYY-MM-DD",
                   help=f"ignore every dated row after this day (default {DEFAULT_UNTIL})")
    if extra:
        extra(p)
    args = p.parse_args(argv)
    try:
        date.fromisoformat(args.until)
    except ValueError:
        print(f"--until {args.until!r} is not a YYYY-MM-DD date", file=sys.stderr)
        return 2
    try:
        result = compute(args)
    except CannotRun as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (st.StatisticsError, ZeroDivisionError, KeyError, TypeError, ValueError, AttributeError) as exc:
        print(f"cannot compute from the inputs up to {args.until}: {exc!r}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1, sort_keys=False))
    return 0

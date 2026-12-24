"""Rebuild what each trader's order faced when it was written.

For every order the ten traders authored up to the cut-off, this module joins
the order to the ledger as it stood just before: the shares held and their
average cost (replayed from the broker's fills, on the fill clock), the newest
stored close, the size of the order as a share of the book. ``reasoning.py``
checks the agents' own figures against it.

Run as a script, it writes the reading packs used for the hand and model
reading of every decision: one text file per part, one block per decision, the
facts on the first line and the agent's words under it.

    .venv/bin/python scripts/post_mortem/decisions.py ROOT --packs DIR [--parts 3]

Exit 0 when written, 2 when an input is missing.
"""

from __future__ import annotations

import argparse
import bisect
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from scripts.post_mortem import record as rec  # noqa: E402


class Prices:
    """A ticker's stored closes, highs and lows, read once."""

    def __init__(self, root: Path, until: str) -> None:
        self.root, self.until, self._bars = root, until, {}

    def bars(self, ticker: str) -> list[dict]:
        if ticker not in self._bars:
            path = self.root / f"data/market/ohlcv/{ticker}.jsonl"
            rows = [r for r in rec.jsonl_rows(path) if r["date"] <= self.until and r.get("close")] if path.exists() else []
            self._bars[ticker] = sorted(rows, key=lambda r: r["date"])
        return self._bars[ticker]

    def before(self, ticker: str, day: str, n: int) -> list[dict]:
        """The last ``n`` bars dated on or before ``day``."""
        rows = self.bars(ticker)
        i = bisect.bisect_right([r["date"] for r in rows], day)
        return rows[max(0, i - n):i]


def _events(root: Path, until: str, orders: dict[str, dict]) -> dict[str, list[tuple[str, dict, dict]]]:
    out: dict[str, list] = {}
    for f in rec.fills(root, until):
        o = orders.get(f["order_id"])
        if o is None:
            raise rec.CannotRun(f"fill {f['order_id']} has no order in the outbox")
        out.setdefault(o["agent_id"], []).append((f["ts_filled"] or f["file_day"], f, o))
    for rows in out.values():
        rows.sort(key=lambda r: r[0])
    return out


def replay(root: Path, until: str) -> list[dict]:
    """Every trader order with its context, oldest first."""
    orders = rec.orders(root, until)
    events = _events(root, until, orders)
    prices = Prices(root, until)
    out = []
    for book in rec.BOOKS:
        snaps = rec.snapshots(root, book, until)
        days = [s["date"] for s in snaps]
        mine = sorted((o for o in orders.values() if o["agent_id"] == book), key=lambda o: (o["ts"], o["order_id"]))
        queue = list(events.get(book, []))
        held: dict[str, list[float]] = {}  # ticker -> [shares, average native cost]
        for o in mine:
            while queue and queue[0][0] < o["ts"]:
                _, f, src = queue.pop(0)
                n, price = float(src["shares"]), float(f["fill_price"])
                shares, cost = held.get(src["ticker"], [0.0, 0.0])
                if src["action"] == "BUY":
                    held[src["ticker"]] = [shares + n, (shares * cost + n * price) / (shares + n)]
                else:
                    left = shares - n
                    if left > 1e-9:
                        held[src["ticker"]] = [left, cost]
                    else:
                        held.pop(src["ticker"], None)
            shares, cost = held.get(o["ticker"], [0.0, 0.0])
            bar = prices.before(o["ticker"], o["day"], 2)
            i = bisect.bisect_left(days, o["day"])
            snap = snaps[max(0, i - 1)]
            out.append({
                **{k: o.get(k) for k in ("order_id", "day", "agent_id", "action", "ticker", "shares", "trigger", "reasoning")},
                "held": round(shares, 6),
                "avg_cost": cost or None,
                "close": bar[-1]["close"] if bar else None,
                "previous_close": bar[0]["close"] if len(bar) == 2 else None,
                "book_value": float(snap["portfolio_value"]),
            })
    return out


def unrealised_pct(row: dict) -> float | None:
    if not row["avg_cost"] or not row["close"]:
        return None
    return (row["close"] / row["avg_cost"] - 1) * 100


def _block(row: dict, status: dict[str, str]) -> str:
    trig = row["trigger"]
    gain = unrealised_pct(row)
    facts = [row["order_id"][4:], row["action"], row["ticker"], f"{row['shares']:g} sh"]
    facts.append(f"IF {trig['op']} {trig['level']:g}" if trig else "AT MARKET")
    closes = [c for c in (row["previous_close"], row["close"]) if c]
    facts.append("last closes " + " then ".join(f"{c:.5g}" for c in closes) if closes else "no stored close")
    facts.append(f"held {row['held']:g} @ {row['avg_cost']:.4g} ({gain:+.1f}%)" if gain is not None else "held 0")
    facts.append(f"-> {status.get(row['order_id'], 'pending')}")
    return "[" + " | ".join(facts) + "]\n" + " ".join((row["reasoning"] or "").split())


def outcomes(root: Path, until: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted((root / "data/orders/inbox").glob("*.jsonl")):
        if path.stem > until:
            continue
        for r in rec.jsonl_rows(path):
            if (r.get("ts_filled") or path.stem)[:10] <= until:
                out[r["order_id"]] = "filled" if r["status"] == "filled" else (r.get("reason") or r["status"])
    return out


def manager_blocks(root: Path, until: str) -> list[str]:
    out = []
    for path in sorted((root / "data/orders/manager-review").glob("20*.json")):
        if path.stem > until:
            continue
        d = rec.load_json(path)
        head = f"[{path.stem}_the-manager | conviction {d.get('conviction')}"
        lines = [head + "]", " ".join((d.get("hold_reasoning") or "(no hold note)").split())]
        for p in d.get("positions") or []:
            lines.append(f"  * {p['action']} {p['ticker']} EUR {p.get('size_eur')} trigger {p.get('trigger')}: " + " ".join((p.get("reasoning") or "").split()))
        out.append("\n".join(lines))
    if not out:
        raise rec.CannotRun("no Manager review up to the cut-off")
    return out


def write_packs(root: Path, until: str, folder: Path, parts: int) -> list[Path]:
    status = outcomes(root, until)
    blocks = [_block(r, status) for r in replay(root, until)] + manager_blocks(root, until)
    total = sum(len(b) for b in blocks)
    folder.mkdir(parents=True, exist_ok=True)
    paths, part, size = [], [], 0
    for b in blocks:
        part.append(b)
        size += len(b)
        if size >= total / parts and len(paths) < parts - 1:
            paths.append(folder / f"pack-{len(paths) + 1}.txt")
            paths[-1].write_text("\n\n".join(part) + "\n", encoding="utf-8")
            part, size = [], 0
    paths.append(folder / f"pack-{len(paths) + 1}.txt")
    paths[-1].write_text("\n\n".join(part) + "\n", encoding="utf-8")
    return paths


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", type=Path, metavar="ROOT")
    p.add_argument("--packs", type=Path, required=True, metavar="DIR")
    p.add_argument("--parts", type=int, default=3)
    p.add_argument("--until", default=rec.DEFAULT_UNTIL)
    args = p.parse_args(argv)
    try:
        for path in write_packs(args.root, args.until, args.packs, args.parts):
            print(json.dumps({"path": str(path), "bytes": path.stat().st_size}))
    except (rec.CannotRun, KeyError, TypeError, ValueError) as exc:
        print(f"cannot write the packs: {exc!r}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

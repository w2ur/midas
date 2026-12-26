"""Cancel every conditional order still pending when the desk closes.

One-off, for the closure announced in METHODOLOGY `#desk-closed-2026-12-26`.
Each pending order of both channels (traders and the Manager) gets one inbox row,
`status: rejected`, `reason: DESK_CLOSED`, then its pending file is removed. No
book moves and no price is read. `CANCELLED_BY_AGENT` would be false here: no
agent asked for it.

    .venv/bin/python scripts/close_desk.py            # lists, writes nothing
    .venv/bin/python scripts/close_desk.py --apply

Exit 0 done or listed; exit 2 when a pending file cannot be read or already has
an inbox row (nothing is written: an order that may have filled is not ours to
cancel).
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from engine.config import get_config  # noqa: E402
from engine.orders import Fill, append_fill  # noqa: E402
from engine.paper_broker import _current_commit_sha  # noqa: E402
from engine.triggers import delete_pending, list_pending  # noqa: E402

REASON = "DESK_CLOSED"
#: (pending folder, inbox folder) per channel, under the orders directory.
CHANNELS = (("pending", "inbox"), ("manager-pending", "manager-inbox"))


def close(now: datetime, *, apply: bool) -> list[str]:
    """Ids of the orders cancelled (or that would be). Raises ValueError before any write."""
    orders_dir = get_config().orders_dir
    plan = []
    for pending_name, inbox_name in CHANNELS:
        pending_dir, inbox_dir = orders_dir / pending_name, orders_dir / inbox_name
        orders = list_pending(pending_dir)
        files = list(pending_dir.glob("*.json")) if pending_dir.exists() else []
        if len(files) != len(orders):
            raise ValueError(f"{pending_name}: {len(files)} files, {len(orders)} readable")
        seen = "".join(p.read_text(encoding="utf-8") for p in sorted(inbox_dir.glob("*.jsonl")))
        for order in orders:
            if f'"{order.order_id}"' in seen:
                raise ValueError(f"{order.order_id} is pending and already has an inbox row")
            plan.append((order, pending_dir, inbox_dir))
    if apply:
        sha = _current_commit_sha()
        for order, pending_dir, inbox_dir in plan:
            append_fill(
                now.date(),
                Fill(
                    order_id=order.order_id,
                    ts_filled=now,
                    status="rejected",
                    fill_price=None,
                    fill_currency=None,
                    notional_base=None,
                    fees=None,
                    reason=REASON,
                    executed_sha=sha,
                ),
                inbox_dir=inbox_dir,
            )
            delete_pending(order.order_id, pending_dir=pending_dir)
    return [order.order_id for order, _, _ in plan]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        ids = close(datetime.now(timezone.utc), apply=args.apply)
    except ValueError as exc:
        print(f"UNKNOWN: {exc}. Nothing was written.", file=sys.stderr)
        return 2
    print("\n".join(ids))
    print(f"{len(ids)} orders {'cancelled' if args.apply else 'would be cancelled'} ({REASON})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""scripts/close_desk.py: the one-off cancellation of pending orders at closure."""

import json
import re
from datetime import datetime, timezone

import pytest

from engine.config import get_config
from scripts import close_desk

NOW = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)


def _order(order_id: str, agent: str) -> dict:
    return {
        "order_id": order_id, "agent_id": agent, "ts": "2026-12-24T22:00:00+00:00",
        "action": "SELL", "ticker": "KO", "shares": 1.0, "currency": "USD",
        "reasoning": "stop", "trigger": {"op": "<=", "level": 1.0}, "expires": "2027-01-29",
    }


@pytest.fixture
def orders_dir(midas_data_root):
    root = get_config().orders_dir
    assert midas_data_root in root.parents
    for channel, order_id, agent in (
        ("pending", "ord_2026-12-24_satoshi_001", "satoshi"),
        ("manager-pending", "ord_2026-12-24_the-manager_001", "the-manager"),
    ):
        (root / channel).mkdir(parents=True)
        (root / channel / f"{order_id}.json").write_text(json.dumps(_order(order_id, agent)))
    return root


def _files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_dry_run_writes_nothing(orders_dir):
    before = _files(orders_dir)
    assert len(close_desk.close(NOW, apply=False)) == 2
    assert _files(orders_dir) == before


def test_apply_files_one_row_per_order_in_its_own_channel(orders_dir):
    close_desk.close(NOW, apply=True)
    for channel, order_id in (
        ("inbox", "ord_2026-12-24_satoshi_001"),
        ("manager-inbox", "ord_2026-12-24_the-manager_001"),
    ):
        rows = [json.loads(x) for x in (orders_dir / channel / "2026-12-26.jsonl").read_text().splitlines()]
        assert [(r["order_id"], r["status"], r["reason"]) for r in rows] == [(order_id, "rejected", "DESK_CLOSED")]
    assert not list(orders_dir.glob("*pending/*.json"))
    assert close_desk.close(NOW, apply=True) == []


@pytest.mark.parametrize("fault", ["unreadable", "already_filed"])
def test_a_doubtful_order_stops_everything(orders_dir, fault):
    if fault == "unreadable":
        (orders_dir / "pending" / "ord_x.json").write_text("{")
    else:
        (orders_dir / "manager-inbox").mkdir()
        (orders_dir / "manager-inbox" / "2026-12-25.jsonl").write_text(
            json.dumps({"order_id": "ord_2026-12-24_the-manager_001", "status": "filled"}) + "\n"
        )
    before = _files(orders_dir)
    assert close_desk.main(["--apply"]) == 2
    assert _files(orders_dir) == before


def test_the_site_explains_the_code_the_script_writes():
    source = (close_desk.REPO / "site" / "src" / "lib" / "closure-rails.ts").read_text(encoding="utf-8")
    assert re.findall(r'code:\s*"([A-Z_]+)"', source) == [close_desk.REASON]

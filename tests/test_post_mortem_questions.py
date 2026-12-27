"""The post-mortem's question scripts on a synthetic desk: answers, exit codes, controls that fail.

One small desk is built under tmp_path: ten books over 130 weekdays, one order
per book, a dollar that rises steadily against the euro. Each script must find
what was planted, exit 2 without its input, and change its answer when the thing
it checks is broken.
"""

from __future__ import annotations

import csv
import json
import subprocess
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.post_mortem import (
    coinflip_paths,
    coinflip_spread,
    cost,
    decisions,
    euro_reference,
    incidents,
    judgement,
    mandates,
    readers,
    reasoning,
    record,
    skill,
)

N = 130
FIRST = date(2026, 6, 15)
FUND = {"steady-eddie-eur": "VGK", "sharp-shooter-eur": "VGK", "yolo-sapiens-eur": "VGK", "world": "URTH",
        "goldfinger": "4GLD.DE", "satoshi": "BTC-EUR", "monsieur-forex": "EUR_CASH_FLAT"}
CLOSES = 100.0


def _weekdays(n: int) -> list[str]:
    out, d = [], FIRST
    while len(out) < n:
        if d.isoweekday() < 6:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


DAYS = _weekdays(N)
UNTIL = DAYS[-1]


def _json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


def _jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def _order(book: str, day: str, n: int, action: str, text: str, trigger=None, ticker="AAA") -> dict:
    return {"order_id": f"ord_{day}_{book}_{n:03d}", "ts": f"{day}T20:00:00Z", "agent_id": book, "action": action,
            "ticker": ticker, "shares": 5, "reasoning": text, "currency": "EUR", "trigger": trigger, "expires": None}


@pytest.fixture
def desk(tmp_path: Path) -> Path:
    root = tmp_path
    rng = np.random.default_rng(3)
    eurusd = [1.20 * (0.90 ** (i / (N - 1))) for i in range(N)]  # the dollar gains 11.1%
    fund = [50.0 for _ in range(N)]  # flat in dollars
    for ticker, prices in (("EURUSD=X", eurusd), ("URTH", fund), ("VGK", fund), ("AAA", [CLOSES + i for i in range(N)])):
        _jsonl(root / f"data/market/ohlcv/{ticker}.jsonl",
               [{"date": d, "open": p, "high": p, "low": p, "close": p} for d, p in zip(DAYS, prices)])
    _json(root / "data/tickers.json", {"VGK": {"currency": "USD"}, "URTH": {"currency": "USD"}, "SPY": {"currency": "USD"},
                                      "4GLD.DE": {"currency": "EUR"}, "BTC-EUR": {"currency": "EUR"},
                                      "AAA": {"currency": "EUR"}})
    (root / "roster.yaml").write_text(json.dumps({"agents": {
        b: {"home_currency": "USD" if b.endswith("-usd") else "EUR", "max_positions": 5,
            "benchmark": {"ticker": FUND.get(b, "SPY")}} for b in record.BOOKS}}))
    _json(root / "data/baselines/global/msci_world.json", [{"date": d, "portfolio_value": 10000.0} for d in DAYS])
    outbox: dict[str, list] = {DAYS[0]: [], DAYS[1]: []}
    inbox = []
    for b in record.BOOKS:
        walk = 10000 * np.cumprod(1 + rng.normal(0, 0.01, N))
        _json(root / f"data/portfolios/{b}/snapshots.json",
              [{"date": d, "portfolio_value": float(v), "cash": float(v) / 2, "positions_value": float(v) / 2}
               for d, v in zip(DAYS, walk)])
        flat = b in FUND and FUND[b] in ("VGK", "URTH", "EUR_CASH_FLAT")
        bench = [10000.0] * N if flat else list(10000 * np.cumprod(1 + rng.normal(0, 0.01, N)))
        _json(root / f"data/baselines/{b}/benchmark.json", [{"date": d, "portfolio_value": float(v)} for d, v in zip(DAYS, bench)])
        coin = 10000 * np.cumprod(1 + rng.normal(0, 0.01, N))
        _json(root / f"data/baselines/{b}/coinflip.json", [{"date": d, "portfolio_value": float(v)} for d, v in zip(DAYS, coin)])
        _json(root / f"data/portfolios/{b}/portfolio.json", {"cash": 9500.0})
        _json(root / f"data/portfolios/{b}/trades.json",
              [{"timestamp": f"{DAYS[0]}T20:00:00Z", "action": "BUY", "total": 499.0, "fees": 1.0}])
        buy = _order(b, DAYS[0], 1, "BUY", "AAA closed 100.00. Cheap at 12x earnings, 5% of book, out below 90.")
        sell = _order(b, DAYS[1], 1, "SELL", "Stop under my €100.00 entry.", {"op": "<=", "level": 90.0})
        outbox[DAYS[0]].append(buy)
        outbox[DAYS[1]].append(sell)
        inbox.append({"order_id": buy["order_id"], "ts_filled": f"{DAYS[0]}T20:30:00Z", "status": "filled",
                      "fill_price": 100.0, "fees": 1.0})
    for day, rows in outbox.items():
        _jsonl(root / f"data/orders/outbox/{day}.jsonl", rows)
    _jsonl(root / f"data/orders/inbox/{DAYS[0]}.jsonl", inbox)
    _jsonl(root / f"data/orders/cancels/{DAYS[2]}.jsonl",
           [{"target_order_id": outbox[DAYS[1]][0]["order_id"], "agent_id": record.BOOKS[0]}])
    for m in ("the-manager", "baseline-manager"):
        share = 0.8 if m == "the-manager" else 0.2
        _json(root / f"data/portfolios/{m}/snapshots.json",
              [{"date": d, "portfolio_value": 5000.0, "positions_value": 5000.0 * share} for d in DAYS])
    _json(root / f"data/orders/manager-review/{DAYS[0]}.json",
          {"date": DAYS[0], "conviction": 5, "hold_reasoning": "Nothing to do.", "positions": []})
    for i, d in enumerate(DAYS):
        counted = i > N // 2
        _json(root / f"data/output/{d}.json",
              {"session_costs": {"total_dispatches": 33 if counted else 0, "total_est_tokens": 1000 if counted else 0}})
    return root


def _run(module, root: Path, capsys, *args: str) -> tuple[int, dict | None, str]:
    code = module.main([str(root), "--until", UNTIL, *args])
    cap = capsys.readouterr()
    return code, json.loads(cap.out) if cap.out else None, cap.err


# --- record.py ------------------------------------------------------------


@given(st.floats(0.5, 2.0), st.floats(0.5, 2.0))
def test_a_flat_dollar_price_gains_exactly_what_the_dollar_gains(tmp_path_factory, first, last):
    root = tmp_path_factory.mktemp("fx")
    (root / "roster.yaml").write_text(json.dumps({"agents": {"world": {
        "home_currency": "EUR", "benchmark": {"ticker": "URTH"}}}}))
    _json(root / "data/tickers.json", {"URTH": {"currency": "USD"}})
    _json(root / "data/baselines/world/benchmark.json", [{"date": d, "portfolio_value": 100.0} for d in DAYS[:2]])
    _jsonl(root / "data/market/ohlcv/EURUSD=X.jsonl", [{"date": d, "close": c} for d, c in zip(DAYS, (first, last))])
    out, quoted = record.benchmark_in_book_currency(root, "world", UNTIL)
    assert quoted == "USD"
    assert out[DAYS[0]] == pytest.approx(100.0, rel=1e-6)
    assert out[DAYS[1]] == pytest.approx(100.0 * first / last, rel=1e-6)


# --- skill.py -------------------------------------------------------------


def test_skill_converts_the_dollar_benchmark_of_a_euro_book(desk, capsys):
    code, out, _ = _run(skill, desk, capsys)
    assert code == 0
    world = next(r for r in out["books"] if r["book"] == "world")
    assert world["benchmark_published_pct"] == 0.0
    assert world["benchmark_book_currency_pct"] == pytest.approx(11.11, abs=0.01)
    assert world["lead_published_pp"] - world["lead_pp"] == pytest.approx(11.11, abs=0.02)
    # Control: with a dollar that does not move, both leads agree.
    path = desk / "data/market/ohlcv/EURUSD=X.jsonl"
    _jsonl(path, [{"date": d, "close": 1.1} for d in DAYS])
    _, still, _ = _run(skill, desk, capsys)
    world = next(r for r in still["books"] if r["book"] == "world")
    assert world["lead_published_pp"] == world["lead_pp"]


def test_skill_finds_no_winner_in_noise_and_finds_a_planted_one(desk, capsys):
    _, out, _ = _run(skill, desk, capsys)
    assert out["best_book"]["familywise_p"] > 0.05
    path = desk / "data/portfolios/satoshi/snapshots.json"
    rows = json.loads(path.read_text())
    for i, r in enumerate(rows):
        r["portfolio_value"] *= 1.02**i
        r["positions_value"] *= 1.02**i
    _json(path, rows)
    _, planted, _ = _run(skill, desk, capsys)
    assert planted["best_book"]["book"] == "satoshi"
    assert planted["best_book"]["familywise_p"] < 0.01
    assert "satoshi" in planted["books_whose_interval_excludes_zero"]
    before, after = (next(r for r in o["books"] if r["book"] == "satoshi")["market_adjusted"] for o in (out, planted))
    assert abs(before["t"]) < 3 < after["t"]


def test_skill_sets_aside_what_the_market_explains():
    bench = [0.01, -0.02, 0.03, 0.0, -0.01, 0.02]
    own = [0.5 * b + a for b, a in zip(bench, (0.0049, 0.0051, 0.005, 0.005, 0.0051, 0.0049))]
    row, _ = skill._market_adjusted(own, bench)
    assert row["slope"] == pytest.approx(0.5, abs=0.01) and row["lead_pp"] == pytest.approx(3.0, abs=0.02)
    flat, _ = skill._market_adjusted(own, [0.0] * 6)
    assert flat["slope"] == 0.0 and flat["lead_pp"] == pytest.approx(sum(own) * 100, abs=0.01)


def test_skill_exits_2_without_a_coin_flip(desk, capsys):
    (desk / "data/baselines/world/coinflip.json").unlink()
    code, out, err = _run(skill, desk, capsys)
    assert (code, out) == (2, None) and "coinflip.json" in err


# --- euro_reference.py ----------------------------------------------------


def test_the_reference_is_recognised_as_dollars_and_the_exposure_sum_moves(desk, capsys):
    code, out, _ = _run(euro_reference, desk, capsys)  # the default window starts on DAYS[1]
    assert code == 0
    assert out["tracks"] == "dollars"
    assert out["window_as_published"]["exposure_leg_pp"] == 0.0
    assert out["window_in_euros"]["exposure_leg_pp"] == pytest.approx(0.6 * out["window_in_euros"]["market_return_pct"], abs=0.5)


def test_a_converted_reference_is_recognised_as_euros(desk):
    rates = record.closes(desk, "EURUSD=X", UNTIL)
    _json(desk / "data/baselines/global/msci_world.json",
          [{"date": d, "portfolio_value": 10000.0 * rates[DAYS[0]] / rates[d]} for d in DAYS])
    out = euro_reference.compute(desk, UNTIL, start=DAYS[1])
    assert out["tracks"] == "euros"
    assert out["window_as_published"] == out["window_in_euros"]


def test_a_reference_that_follows_neither_exits_2(desk, capsys):
    _json(desk / "data/baselines/global/msci_world.json",
          [{"date": d, "portfolio_value": 10000.0 + 40 * i} for i, d in enumerate(DAYS)])
    code, out, err = _run(euro_reference, desk, capsys)
    assert (code, out) == (2, None) and "neither" in err


# --- mandates.py ----------------------------------------------------------


def test_mandates_counts_orders_and_flags_only_a_quiet_book(desk, capsys):
    path = desk / "data/portfolios/monsieur-forex/snapshots.json"
    _json(path, [{**r, "portfolio_value": 10000.0 + (i % 7)} for i, r in enumerate(json.loads(path.read_text()))])
    code, out, _ = _run(mandates, desk, capsys)
    assert code == 0
    assert (out["orders"], out["fills"], out["own_cancels"], out["sessions"]) == (20, 10, 1, N)
    assert out["too_quiet"] == ["monsieur-forex"]
    # Control: the same book with an ordinary amount of movement is not flagged.
    _json(path, json.loads((desk / "data/portfolios/world/snapshots.json").read_text()))
    _, loud, _ = _run(mandates, desk, capsys)
    assert loud["too_quiet"] == []


def test_mandates_exits_2_without_bundles(desk, capsys):
    for p in (desk / "data/output").glob("*.json"):
        p.unlink()
    code, out, err = _run(mandates, desk, capsys)
    assert (code, out) == (2, None) and "bundle" in err


# --- decisions.py and reasoning.py ----------------------------------------


def test_replay_knows_what_was_held_when_the_order_was_written(desk):
    rows = {r["order_id"]: r for r in decisions.replay(desk, UNTIL)}
    first, second = (rows[f"ord_{d}_world_001"] for d in DAYS[:2])
    assert (first["held"], first["avg_cost"]) == (0.0, None)
    assert (second["held"], second["avg_cost"]) == (5.0, 100.0)
    assert decisions.unrealised_pct(second) == pytest.approx(1.0)


def test_packs_hold_every_decision_once(desk):
    paths = decisions.write_packs(desk, UNTIL, desk / "packs", 3)
    text = "\n".join(p.read_text() for p in paths)
    assert sum(line.startswith("[") for line in text.splitlines()) == 21
    assert f"[{DAYS[0]}_the-manager" in text


def _claims(root: Path, rows: list[dict]) -> None:
    head = {"check": "", "order_id": "", "stated": "", "verdict": "", "why": "", "excerpt": ""}
    path = root / reasoning.CLAIMS
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(head))
        w.writeheader()
        w.writerows(rows)


def test_reasoning_passes_true_figures_and_demands_a_verdict_on_a_false_one(desk, capsys, monkeypatch):
    monkeypatch.setattr(reasoning, "PERSONA_FIX", DAYS[1])
    path = desk / f"data/orders/outbox/{DAYS[1]}.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    rows.append(_order("steady-eddie-eur", DAYS[1], 2, "BUY", "A 5% of book starter."))
    _jsonl(path, rows)
    _claims(desk, [])
    code, out, _ = _run(reasoning, desk, capsys)
    assert code == 0
    assert out["all"]["wrong"] == 0 and out["checks"]["close"]["matched_by_machine"] == 10
    assert (out["outside"]["with_figure_before"], out["outside"]["with_figure_after"]) == (2, 0)

    path = desk / f"data/orders/outbox/{DAYS[0]}.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    rows[0]["reasoning"] = "AAA closed 131.70. A 5% of book starter."
    _jsonl(path, rows)
    code, out, err = _run(reasoning, desk, capsys)
    assert (code, out) == (2, None) and "no verdict" in err

    wrong = {"check": "close", "order_id": rows[0]["order_id"], "stated": "131.70", "verdict": "wrong", "why": "x"}
    _claims(desk, [wrong])
    code, out, _ = _run(reasoning, desk, capsys)
    assert code == 0 and out["checks"]["close"]["wrong"] == 1

    _claims(desk, [wrong, {**wrong, "stated": "7.77"}])
    code, _, err = _run(reasoning, desk, capsys)
    assert code == 2 and "match no unmatched figure" in err


@given(st.decimals("1", "9999", places=2), st.floats(0.004, 0.2))
def test_a_figure_matches_itself_and_not_a_moved_one(value, shift):
    text = str(value)
    assert reasoning.matches(text, [float(value)])
    if float(value) * shift > 0.02:
        assert not reasoning.matches(text, [float(value) * (1 + shift)])


# --- judgement.py ---------------------------------------------------------


def _codes(root: Path) -> list[dict]:
    return [{"id": i, "ground": "tape", "exit": "y", "outside": "n", "loss": "-", "conflict": "n", "note": ""}
            for i in judgement.expected_ids(root, UNTIL)]


def test_judgement_needs_every_decision_and_every_sampled_check(desk, capsys):
    rows = _codes(desk)
    rows[3]["conflict"] = "y"
    folder = desk / judgement.FOLDER
    _csv(folder / "decisions.csv", rows)
    rows = [{**r, "fault": "platform" if r["conflict"] == "y" else ""} for r in rows]
    _csv(folder / "decisions_checked.csv", rows)
    code, out, _ = _run(judgement, desk, capsys)
    assert code == 0
    assert out["decisions"] == 21 and out["conflicts"]["by_fault"] == {"platform": 1}
    assert out["agreement_on_random_sample"]["ground"]["pct"] == 100.0

    checked = [{**r, "ground": "news"} for r in rows]
    _csv(folder / "decisions_checked.csv", checked)
    _, out, _ = _run(judgement, desk, capsys)
    assert out["agreement_on_random_sample"]["ground"]["pct"] == 0.0

    _csv(folder / "decisions_checked.csv", [{**r, "fault": ""} for r in rows])
    code, _, err = _run(judgement, desk, capsys)
    assert code == 2 and "needs a fault" in err

    _csv(folder / "decisions_checked.csv", rows[:5])
    code, _, err = _run(judgement, desk, capsys)
    assert code == 2 and "not checked" in err

    _csv(folder / "decisions.csv", rows[1:])
    code, _, err = _run(judgement, desk, capsys)
    assert code == 2 and "1 missing" in err


# --- incidents.py ---------------------------------------------------------

LOG = """# Methodology

## Changelog

- <a id="price-bug"></a>**2026-07-01 — A price was wrong. No row moves.** The guard filed an issue the same day.
- **2026-06-20 — Fees added.** Fills now carry a fee.
"""


def _incident(**over) -> dict:
    return {"id": "price", "kind": "incident", "class": "data", "caught_by": "guard", "start": DAYS[0], "end": DAYS[3],
            "rows_moved": "4", "sessions_lost": "", "disclosed": "yes", "what": "A price was wrong.",
            "source": "METHODOLOGY.md#price-bug", "evidence": "A price was wrong", "caught_source": "",
            "caught_evidence": "The guard filed an issue the same day", **over}


def _incident_desk(root: Path, rows: list[dict]) -> None:
    (root / "METHODOLOGY.md").write_text(LOG)
    _json(root / incidents.ISSUES, {"read_on": "2026-12-24", "issues": [
        {"number": 7, "created": DAYS[4], "closed": None, "comments": 0, "title": "session concerns x"}]})
    _csv(root / incidents.TABLE, rows)


FEES = _incident(id="fees", kind="change", source="METHODOLOGY.md#2026-06-20 — Fees added", evidence="Fills now carry a fee",
                 caught_evidence="", **{"class": "", "caught_by": ""}, start="", end="", rows_moved="")


def test_incidents_accepts_a_table_that_holds(desk, capsys):
    _incident_desk(desk, [_incident(), FEES])
    code, out, _ = _run(incidents, desk, capsys)
    assert code == 0
    assert (out["incidents"], out["changes"], out["published_rows_moved"], out["median_days"]) == (1, 1, 4, 4)
    assert out["session_concerns"]["open_without_answer"] == 1


@pytest.mark.parametrize("rows,reason", [
    ([_incident(evidence="A price was right"), FEES], "not in METHODOLOGY.md#price-bug"),
    ([_incident()], "changelog entry not in the table"),
    ([_incident(caught_evidence=""), FEES], "quotes nothing"),
    ([_incident(sessions_lost=DAYS[2]), FEES], "weekdays without a session"),
    ([_incident(end="2026-01-01"), FEES], "dates"),
    ([_incident(caught_by="luck"), FEES], "unknown"),
])
def test_incidents_refuses_a_table_that_does_not(desk, capsys, rows, reason):
    _incident_desk(desk, rows)
    code, out, err = _run(incidents, desk, capsys)
    assert (code, out) == (2, None) and reason in err


def test_incidents_sees_a_session_nobody_wrote_down(desk, capsys):
    _incident_desk(desk, [_incident(), FEES])
    (desk / f"data/output/{DAYS[10]}.json").unlink()
    code, _, err = _run(incidents, desk, capsys)
    assert code == 2 and DAYS[10] in err


# --- cost.py and readers.py -----------------------------------------------


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True)


def _cost_desk(root: Path, monkeypatch) -> None:
    _json(root / "docs/post-mortem/inputs/actions-minutes.json", {"read_on": "2026-12-24", "items": [
        {"date": DAYS[0], "minutes": 90.0, "gross_usd": 0.54, "net_usd": 0.0},
        {"date": "2099-01-01", "minutes": 9e9, "gross_usd": 1.0, "net_usd": 1.0}]})
    _json(root / "docs/post-mortem/inputs/actions-runs.json", {"items": [
        {"conclusion": "success", "runs": 9}, {"conclusion": "failure", "runs": 1}]})
    monkeypatch.setenv("GIT_COMMITTER_DATE", f"{DAYS[0]}T12:00:00Z")
    _git(root, "init", "-q")
    for subject in ("feat: a", "fix: b", "fix(x): c", "chore: d"):
        _git(root, "commit", "-q", "--allow-empty", "-m", subject)


def test_cost_counts_what_was_counted_and_names_what_was_not(desk, capsys, monkeypatch):
    _cost_desk(desk, monkeypatch)
    code, out, _ = _run(cost, desk, capsys)
    assert code == 0
    assert (out["actions"]["minutes"], out["actions"]["runs"], out["actions"]["failed_runs"]) == (90, 10, 1)
    assert out["prompts"]["sessions_counted"] + out["prompts"]["sessions_not_counted"] == N
    assert out["prompts"]["sessions_not_counted"] > 0
    assert out["changes"]["by_kind"] == {"fix": 2, "feat": 1}
    assert "owner_time" in out["unknown"]


def test_cost_exits_2_without_the_minutes(desk, capsys, monkeypatch):
    _cost_desk(desk, monkeypatch)
    (desk / "docs/post-mortem/inputs/actions-minutes.json").unlink()
    code, out, err = _run(cost, desk, capsys)
    assert (code, out) == (2, None) and "actions-minutes.json" in err


READERS = {"read_on": "2026-12-24", "site": {"from": DAYS[-6], "to": DAYS[-1], "visitors": 12, "tracking_since": DAYS[0]},
           "github": {"stars": 1, "forks": 0}, "github_core": {"stars": 2}}


def test_readers_reports_a_dated_week_and_refuses_an_undated_one(desk, capsys):
    path = desk / "docs/post-mortem/inputs/readers.json"
    _json(path, READERS)
    code, out, _ = _run(readers, desk, capsys)
    assert code == 0 and out["visitors_that_week"] == 12 and 0 < out["share_of_experiment_pct"] < 10
    _json(path, {**READERS, "site": {"visitors": 12}})
    assert _run(readers, desk, capsys)[0] == 2
    _json(path, {**READERS, "site": {**READERS["site"], "from": "2030-01-01", "to": "2030-01-08"}})
    assert _run(readers, desk, capsys)[0] == 2


# --- coinflip_spread.py ---------------------------------------------------


def test_a_toss_never_spends_more_than_it_has_and_follows_its_seed():
    dates = DAYS[:20]
    names = ["A", "B", "C", "D"]
    table = [(names, {n: 10.0 + i + j for j, n in enumerate(names)}, 2) for i in range(len(dates))]
    price = lambda t, d: pytest.fail("every name is quoted every day")  # noqa: E731
    one = coinflip_spread.toss("book", dates, table, price, 10_000.0)
    assert one == coinflip_spread.toss("book", dates, table, price, 10_000.0)
    others = {coinflip_spread.toss(f"book#{i}", dates, table, price, 10_000.0) for i in range(20)}
    assert len(others) > 1
    # Prices only rise, so a fully invested path gains and cannot beat the best name held throughout.
    assert 10_000.0 < one <= 10_000.0 * 29 / 10


def test_the_spread_refuses_a_simulation_that_leaves_the_engine_s_path(monkeypatch, capsys, desk):
    row = {"book": "world", "engine_gap_pp": 0.0, "beaten_share_pct": 50.0, "width_pp": 10.0, "return_pct": 0.0,
           "p5_pct": -5.0, "median_pct": 0.0, "p95_pct": 5.0}
    monkeypatch.setattr(coinflip_spread, "book_spread", lambda root, b, *a: {**row, "book": b})
    monkeypatch.setattr(coinflip_spread.replay, "TreeResolver", lambda *a: None)
    assert _run(coinflip_spread, desk, capsys, "--tosses", "2")[0] == 0
    monkeypatch.setattr(coinflip_spread, "book_spread", lambda root, b, *a: {**row, "book": b, "engine_gap_pp": 0.2})
    code, out, err = _run(coinflip_spread, desk, capsys, "--tosses", "2")
    assert (code, out) == (2, None) and "engine's own path" in err


def test_the_curves_must_end_on_the_figures_saved_beside_them():
    end = {"book": "b", "p5_pct": -1.0, "median_pct": 2.0, "p95_pct": 5.0, "return_pct": 3.0}
    row = {"book": "b", "p5_pct": [0.0, -1.0], "median_pct": [0.0, 2.0], "p95_pct": [0.0, 5.0], "agent": [["d1", 0.0], ["d2", 3.0]]}
    coinflip_paths.check([row], {"books": [end]})
    with pytest.raises(record.CannotRun, match="do not end"):
        coinflip_paths.check([row], {"books": [{**end, "p95_pct": 5.5}]})


def test_a_listing_in_pence_is_read_in_pounds(tmp_path):
    # Regression: b32eed7cb went red on Linux only; "GBpUSD=X" names no file there.
    (tmp_path / "data").mkdir()
    (tmp_path / "data/tickers.json").write_text(json.dumps({"RR.L": {"currency": "GBp"}}), encoding="utf-8")
    assert record.ticker_currency(tmp_path, "RR.L") == "GBP"

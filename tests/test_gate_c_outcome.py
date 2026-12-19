"""Unit tests for scripts/gate_c_outcome.py on a synthetic two-book fixture."""

from __future__ import annotations

import pytest

from scripts.gate_c_outcome import MissingInput, score


LEVEL = {"2026-06-16": 100.0, "2026-06-17": 110.0, "2026-06-18": 99.0, "2026-06-19": 99.0}


def _snap(day: str, value: float, positions: float) -> dict:
    return {"date": day, "portfolio_value": value, "cash": value - positions,
            "positions_value": positions}


def _trade(day: str, action: str, ticker: str, shares: float, total: float, fees: float) -> dict:
    return {"timestamp": f"{day}T20:00:00+00:00", "action": action, "ticker": ticker,
            "shares": shares, "price": total / shares, "total": total, "fees": fees}


CCY = {"SAP.DE": "EUR", "NVDA": "USD"}.get

MANAGER_SNAPS = [_snap("2026-06-16", 1000.0, 0.0), _snap("2026-06-17", 1000.0, 500.0),
                 _snap("2026-06-18", 1050.0, 550.0), _snap("2026-06-19", 1100.0, 0.0)]
BASELINE_SNAPS = [_snap(d, v, p) for d, v, p in
                  (("2026-06-16", 1000.0, 0.0), ("2026-06-17", 1000.0, 0.0),
                   ("2026-06-18", 990.0, 300.0), ("2026-06-19", 980.0, 300.0))]
MANAGER_TRADES = [_trade("2026-06-16", "BUY", "NVDA", 2.0, 250.0, 1.0),
                  _trade("2026-06-16", "BUY", "SAP.DE", 1.0, 250.0, 1.0),
                  _trade("2026-06-18", "SELL", "NVDA", 2.0, 350.0, 1.0),
                  _trade("2026-06-30", "BUY", "SAP.DE", 1.0, 100.0, 1.0)]  # outside window
BASELINE_TRADES = [_trade("2026-06-17", "BUY", "SAP.DE", 3.0, 300.0, 1.25)]
REVIEWS = {"2026-06-16": {"positions": []},
           "2026-06-17": {"positions": [{"ticker": "NVDA", "action": "SELL", "size_eur": 0},
                                        {"ticker": "SAP.DE", "action": "SELL", "size_eur": 50}]},
           "2026-06-18": {"positions": []}, "2026-06-19": {"positions": []},
           "2026-07-01": {"positions": [{"ticker": "SAP.DE", "action": "SELL", "size_eur": 0}]}}


def _run(**kw):
    args = dict(manager_snaps=MANAGER_SNAPS, baseline_snaps=BASELINE_SNAPS,
                manager_trades=MANAGER_TRADES, baseline_trades=BASELINE_TRADES,
                reviews=REVIEWS, currency_of=CCY, fix_date="2026-06-19", market_levels=LEVEL,
                start="2026-06-16", end="2026-06-19")
    args.update(kw)
    return score(**args)


def test_returns_gap_fees_and_fill_counts():
    out = _run()
    m, b = out["the-manager"], out["baseline-manager"]
    assert (m["return_pct_net_of_fees"], b["return_pct_net_of_fees"]) == (10.0, -2.0)
    assert out["gap_pp_net_of_fees"] == 12.0
    assert m["fees"] == 3.0 and b["fees"] == 1.25
    assert m["fills_in_window"] == 3 and m["fills_lifetime"] == 4
    assert m["mean_exposure_pct"] == pytest.approx(25.6, abs=0.05)
    assert m["valuation_points"] == 4


def test_tax_on_realised_gain_lowers_the_net_return():
    m = _run()["the-manager"]
    # NVDA: basis 251, proceeds 350 - 1 fee = 349 -> gain 98 -> PFU > 0.
    assert m["pfu_on_realised"] > 0
    assert m["return_pct_net_of_fees_and_tax"] < m["return_pct_net_of_fees"]


def test_noise_statement_reads_lifetime_fills_against_the_threshold():
    assert _run()["noise_statement"] == {"threshold_fills": 100, "manager_fills_lifetime": 4,
                                         "met": False}
    assert _run(threshold_fills=4)["noise_statement"]["met"] is True


def test_dropped_exits_count_only_zero_sized_sells_inside_the_window():
    d = _run()["dropped_zero_exits"]
    assert d["count"] == 1 and d["first"] == {"date": "2026-06-17", "ticker": "NVDA"}


def test_currency_labels_list_foreign_holdings_before_the_fix():
    c = _run()["currency_labels"]
    # Bought 06-16, so held in the 06-17 and 06-18 prompts; sold 06-18, gone by 06-19.
    assert c["unlabelled_foreign_holding_sessions"] == 2
    assert (c["first"]["date"], c["last"]["date"]) == ("2026-06-17", "2026-06-18")
    assert c["tickers"] == ["NVDA"] and c["throughout_window"] is False
    assert _run(fix_date="2026-06-17")["currency_labels"]["throughout_window"] is True


def test_exposure_leg_sums_exposure_difference_times_benchmark_return():
    e = _run()["exposure"]
    # 06-16->17: (0-0)*+10% = 0; 06-17->18: (0.5-0)*-10% = -5pp; 06-18->19: r = 0.
    assert (e["market_return_pct"], e["intervals"], e["exposure_leg_pp"]) == (-1.0, 3, -5.0)
    with pytest.raises(MissingInput):
        _run(market_levels={k: v for k, v in LEVEL.items() if k != "2026-06-18"})


def test_missing_bound_snapshot_is_unknown_not_partial():
    with pytest.raises(MissingInput):
        _run(end="2026-06-20")
    with pytest.raises(MissingInput):
        _run(fix_date=None)

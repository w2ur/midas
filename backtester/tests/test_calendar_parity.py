"""The API runner and the CLI path must hand bt the same price frame."""

from datetime import date

import numpy as np
import pandas as pd

from backtester import runner
from backtester.schemas import SignalConfig
from engine.backtest import run_backtest


class _FakeFetcher:
    """Stands in for MarketDataFetcher: weekday-only closes, one ticker
    missing a holiday (the multi-exchange case)."""

    frame: pd.DataFrame

    def __init__(self, *args, **kwargs):
        pass

    def fetch_prices(self, tickers, start, end):
        return type(self).frame.copy()


def _frame() -> pd.DataFrame:
    dates = pd.bdate_range("2023-01-02", periods=320)
    rng = np.random.default_rng(7)
    data = {
        t: 100 * np.cumprod(1 + rng.normal(0.0008, 0.015, len(dates)))
        for t in ["AAA", "BBB", "CCC"]
    }
    df = pd.DataFrame(data, index=dates)
    df.loc[dates[100], "CCC"] = np.nan  # a holiday on one exchange only
    return df


def test_api_runner_matches_cli_path(monkeypatch):
    # Regression: c12b7db6a — the API runner
    # reindexed to calendar days, so rolling windows counted weekends and
    # bt annualised zero-return weekend rows; the CLI path did not.
    _FakeFetcher.frame = _frame()
    monkeypatch.setattr(runner, "MarketDataFetcher", _FakeFetcher)
    monkeypatch.setattr(runner, "resolve_universe", lambda u: ["AAA", "BBB", "CCC"])
    config = SignalConfig(
        universe="dow30",
        selector="buy-and-hold",
        manager="equal-weight",
        max_positions=3,
        max_position_pct=40.0,
        min_hold_days=0,
    )
    api = runner.run_signal_backtest(config, date(2023, 1, 2), date(2024, 3, 31), 10000.0)
    cli = run_backtest(
        runner.build_spec_dict(config, capital=10000.0),
        _FakeFetcher.frame,
        initial_capital=10000.0,
    )
    assert len(api.daily_values) == len(cli.daily_values)
    assert api.sharpe == cli.sharpe
    assert api.total_return == cli.total_return

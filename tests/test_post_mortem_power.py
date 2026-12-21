"""power.py and design_power.py on a synthetic ROOT: exit codes and the --until cut-off."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from scripts.post_mortem import design_power, power

# --- power.py -------------------------------------------------------------

N_DAYS = 40
CUT = 29  # index of the --until day among the synthetic sessions


def _days(first: date, n: int) -> list[str]:
    out, d = [], first
    while len(out) < n:
        if d.isoweekday() < 6:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _walk(rng: np.random.Generator, n: int) -> list[float]:
    return list(100 * np.cumprod(1 + rng.normal(0.0005, 0.01, n)))


def _write(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))


def _power_root(root: Path) -> list[str]:
    days = _days(date(2026, 1, 5), N_DAYS)
    rng = np.random.default_rng(7)
    for b in power.BOOKS:
        for rel in (f"data/portfolios/{b}/snapshots.json", f"data/baselines/{b}/benchmark.json",
                    f"data/baselines/{b}/coinflip.json"):
            _write(root / rel, [{"date": d, "portfolio_value": v} for d, v in zip(days, _walk(rng, N_DAYS))])
        _write(root / f"data/portfolios/{b}/trades.json",
               [{"timestamp": f"{days[1]}T20:00:00+00:00"}, {"timestamp": f"{days[-1]}T20:00:00+00:00"}])
    _write(root / "data/leaderboard/current.json",
           {"rows": [{"agent": b, "vs_benchmark_pp": 1.0} for b in power.BOOKS]})
    return days


def test_power_runs_on_a_synthetic_root(tmp_path, capsys):
    _power_root(tmp_path)
    assert power.main([str(tmp_path), "--until", "2026-12-16"]) == 0
    out = capsys.readouterr().out
    assert "[all ten]" in out and "[seven equity books]" in out


def test_power_exits_2_when_an_input_is_missing(tmp_path, capsys):
    _power_root(tmp_path)
    (tmp_path / "data/baselines/world/coinflip.json").unlink()
    assert power.main([str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "coinflip.json" in captured.err


def test_power_exits_2_when_the_cutoff_leaves_nothing(tmp_path, capsys):
    _power_root(tmp_path)
    assert power.main([str(tmp_path), "--until", "2025-01-01"]) == 2
    assert capsys.readouterr().out == ""


def test_power_ignores_rows_after_until(tmp_path, capsys):
    days = _power_root(tmp_path)
    until = days[CUT]
    power.main([str(tmp_path), "--until", until])
    before = capsys.readouterr().out
    assert before
    for rel in ("data/portfolios/steady-eddie-eur/snapshots.json", "data/baselines/world/benchmark.json"):
        path = tmp_path / rel
        rows = json.loads(path.read_text())
        for r in rows[CUT + 1:]:
            r["portfolio_value"] *= 3
        path.write_text(json.dumps(rows))
    power.main([str(tmp_path), "--until", until])
    assert capsys.readouterr().out == before
    # Control: the mutation is visible once the cut-off lets it in.
    power.main([str(tmp_path), "--until", days[-1]])
    assert capsys.readouterr().out != before


def _fills(out: str, book: str) -> int:
    return int(next(line for line in out.splitlines() if line.startswith(book + " ")).split()[2])


def _add_trade(root: Path, book: str, day: str) -> None:
    path = root / f"data/portfolios/{book}/trades.json"
    _write(path, [*json.loads(path.read_text()), {"timestamp": f"{day}T20:00:00+00:00"}])


def test_power_counts_no_fill_after_until(tmp_path, capsys):
    days = _power_root(tmp_path)
    args = [str(tmp_path), "--until", days[CUT]]
    assert power.main(args) == 0
    before = _fills(capsys.readouterr().out, "world")
    _add_trade(tmp_path, "world", days[CUT + 1])
    assert power.main(args) == 0
    assert _fills(capsys.readouterr().out, "world") == before
    # Control: a trade dated before the cut-off moves the column.
    _add_trade(tmp_path, "world", days[CUT - 1])
    assert power.main(args) == 0
    assert _fills(capsys.readouterr().out, "world") == before + 1


def test_power_exits_2_on_a_trade_without_its_date(tmp_path, capsys):
    _power_root(tmp_path)
    _write(tmp_path / "data/portfolios/world/trades.json", [{"ticker": "AAA"}])
    assert power.main([str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "world/trades.json" in captured.err and "timestamp" in captured.err


def test_power_exits_2_on_a_leaderboard_row_without_its_figure(tmp_path, capsys):
    _power_root(tmp_path)
    _write(tmp_path / "data/leaderboard/current.json", {"rows": [{"agent": b} for b in power.BOOKS]})
    assert power.main([str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "vs_benchmark_pp" in captured.err


# --- design_power.py ------------------------------------------------------

FIRST = date(2025, 1, 6)  # a Monday
OHLCV_DAYS = 5 * 80  # 80 weekly bars of weekdays


def _ohlcv_root(root: Path) -> list[str]:
    rng = np.random.default_rng(11)
    days = [d for d in _days(FIRST, OHLCV_DAYS * 2) if date.fromisoformat(d).isoweekday() <= 5][:OHLCV_DAYS]
    names = [f"T{i}" for i in range(8)]
    for uni in ("sp500", "stoxx600"):
        _write(root / f"data/universes/{uni}.json", names)
    for t in names:
        px = _walk(rng, len(days))
        lines = [json.dumps({"date": d, "adj_close": p}) for d, p in zip(days, px)]
        path = root / f"data/market/ohlcv/{t}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
    return days


def _until_friday(days: list[str]) -> str:
    return next(d for d in days[-60:] if date.fromisoformat(d).isoweekday() == 5)


def test_design_power_runs_on_a_synthetic_root(tmp_path, capsys):
    days = _ohlcv_root(tmp_path)
    args = [str(tmp_path), "--until", _until_friday(days), "--sims", "20"]
    assert design_power.main(args) == 0
    out = capsys.readouterr().out
    assert "== sp500" in out and "== stoxx600" in out
    assert design_power.main(args) == 0  # same seed, same figures
    assert capsys.readouterr().out == out


def test_design_power_exits_2_when_an_input_is_missing(tmp_path, capsys):
    days = _ohlcv_root(tmp_path)
    (tmp_path / "data/universes/stoxx600.json").unlink()
    assert design_power.main([str(tmp_path), "--until", _until_friday(days), "--sims", "20"]) == 2
    assert capsys.readouterr().out == ""


def test_design_power_exits_2_when_the_cutoff_leaves_nothing(tmp_path, capsys):
    _ohlcv_root(tmp_path)
    assert design_power.main([str(tmp_path), "--until", "2024-12-31", "--sims", "20"]) == 2
    assert capsys.readouterr().out == ""


def test_design_power_exits_2_on_a_malformed_ohlcv_row(tmp_path, capsys):
    days = _ohlcv_root(tmp_path)
    path = tmp_path / "data/market/ohlcv/T0.jsonl"
    path.write_text(path.read_text() + "[1]\n")
    assert design_power.main([str(tmp_path), "--until", _until_friday(days), "--sims", "20"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "T0.jsonl" in captured.err


def test_design_power_ignores_rows_after_until(tmp_path, capsys):
    days = _ohlcv_root(tmp_path)
    until = _until_friday(days)
    args = [str(tmp_path), "--until", until, "--sims", "20"]
    design_power.main(args)
    before = capsys.readouterr().out
    for path in (tmp_path / "data/market/ohlcv").glob("*.jsonl"):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for r in rows:
            if r["date"] > until:
                r["adj_close"] *= 5
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    design_power.main(args)
    assert capsys.readouterr().out == before
    # Control: the mutation is visible once the cut-off lets it in.
    design_power.main([str(tmp_path), "--until", days[-1], "--sims", "20"])
    assert capsys.readouterr().out != before


def test_design_power_drops_the_running_week_only_when_incomplete(tmp_path):
    days = _ohlcv_root(tmp_path)
    friday = _until_friday(days)
    names = ["T0"]
    _, _, weeks_fri = design_power.weekly_matrix(tmp_path, names, friday)
    wednesday = (date.fromisoformat(friday) - timedelta(days=2)).isoformat()
    _, _, weeks_wed = design_power.weekly_matrix(tmp_path, names, wednesday)
    assert weeks_fri[-1] == date.fromisoformat(friday).isocalendar()[:2]
    assert weeks_wed[-1] == (date.fromisoformat(friday) - timedelta(days=7)).isocalendar()[:2]


def test_design_power_rejects_a_degenerate_sim_count(tmp_path):
    _ohlcv_root(tmp_path)
    assert design_power.main([str(tmp_path), "--sims", "1"]) == 2

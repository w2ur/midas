"""Tests for scripts/benchmark_currency.py: a fund's price ratio does depend on currency."""

from __future__ import annotations

import pytest

from scripts import benchmark_currency as bc
from scripts.gate_c_outcome import MissingInput

RATES = {"2026-04-17": 1.20, "2026-12-15": 1.00}  # one dollar gained 20% in euros
ROWS = [
    {"agent": "eur-book", "currency": "EUR", "return_pct": 5.0, "return_local_pct": 5.0,
     "vs_benchmark_pp": 5.0, "rank": 1},
    {"agent": "usd-book", "currency": "USD", "return_pct": 20.0, "return_local_pct": 0.0,
     "vs_benchmark_pp": -2.0, "rank": 2},
]
FUNDS = {"eur-book": ("VGK", "USD"), "usd-book": ("SPY", "USD")}


def test_a_flat_dollar_fund_gained_what_the_dollar_gained():
    by = {b["agent"]: b for b in bc.leads(ROWS, FUNDS, RATES, "2026-12-16")}
    # Flat in dollars is +20% in euros: a published +5 lead is a 15-point deficit.
    assert by["eur-book"]["benchmark_in_book_currency_pct"] == 20.0
    assert by["eur-book"]["lead_corrected_pp"] == -15.0
    assert by["usd-book"]["lead_corrected_pp"] == by["usd-book"]["lead_published_pp"] == -2.0
    assert (by["eur-book"]["rank_corrected"], by["usd-book"]["rank_corrected"]) == (2, 1)


def test_a_fund_in_the_books_own_currency_is_left_alone():
    by = {b["agent"]: b for b in bc.leads(ROWS, {**FUNDS, "eur-book": ("4GLD.DE", "EUR")},
                                          RATES, "2026-12-16")}
    assert not by["eur-book"]["affected"] and by["eur-book"]["lead_corrected_pp"] == 5.0


def test_an_unhandled_currency_pair_is_refused():
    with pytest.raises(MissingInput):
        bc.leads(ROWS, {**FUNDS, "eur-book": ("ISF.L", "GBP")}, RATES, "2026-12-16")


def test_a_wrong_rate_fails_the_check_against_the_board():
    assert bc.check_rate(RATES, ROWS, "2026-12-16") == pytest.approx(1.2)
    with pytest.raises(MissingInput):
        bc.check_rate({**RATES, "2026-12-15": 1.20}, ROWS, "2026-12-16")


def test_the_figures_quoted_in_methodology_are_the_ones_the_script_prints():
    out = bc.report("2026-12-16")
    got = {b["agent"]: (b["lead_published_pp"], b["lead_corrected_pp"])
           for b in out["books"] if b["affected"]}
    text = (bc.REPO / "METHODOLOGY.md").read_text()
    entry = text[text.index('<a id="benchmark-currency-2026-12-24">'):]
    entry = entry[:entry.index("\n- <a id=")]
    assert set(got) == {"steady-eddie-eur", "sharp-shooter-eur", "yolo-sapiens-eur", "world"}
    for agent, (published, corrected) in got.items():
        row = f"`{agent}`: {published:+.2f}pp published, {corrected:+.2f}pp corrected"
        assert row.replace("-", "−").replace(agent.replace("-", "−"), agent) in entry, row

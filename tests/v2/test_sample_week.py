"""Under the sample's rules, the engine gives the sample's scores.

The sample held its sessions on Monday, Wednesday and Friday *before* the open,
on prices up to the previous close. For the engine that is a session saved just
before midnight the evening before: the first opening after it is that day's.
Its week ended on Friday with that day's cryptocurrency close included.
Its fees and limits are those of the season; its Coin had another seed.

The sample placed no waiting purchase, so this says nothing about those.
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest

from v2.duel.calendar import Calendar
from v2.duel.cast import DUELS
from v2.duel.engine import open_season, percent, run_machines, settle, submit, value

SAMPLE = json.loads((Path(__file__).parent / "sample_week.json").read_text("utf-8"))
MORNINGS = [date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 18)]
EVES = [d - timedelta(days=1) for d in MORNINGS]
CALENDAR = Calendar(
    eve=date(2026, 12, 11),
    start=EVES[0],
    end=date(2026, 12, 18),
    sessions=(*EVES, date(2026, 12, 20)),  # the last one is never reached
    score_days=(date(2026, 12, 18),),
)


def bars(ticker, d):
    row = SAMPLE["bars"][ticker].get(str(d))
    return dict(zip(("open", "high", "low", "close"), row, strict=True)) if row else None


def history(ticker, d):
    return [c for on, c in SAMPLE["history"][ticker].items() if on <= str(d)]


@pytest.fixture(scope="module")
def week():
    season, events = open_season(CALENDAR)
    standings = {}
    for morning, eve in zip(MORNINGS, EVES, strict=True):
        midnight = datetime.combine(morning, time(0), UTC)
        season, new = settle(season, CALENDAR, bars, midnight)
        events += new
        standings[str(morning)] = {
            a: percent(value(b, season.closes), 10_000) for a, b in season.books.items()
        }
        saved = midnight - timedelta(seconds=1)
        for character, orders in SAMPLE["answers"][str(morning)].items():
            season, new = submit(season, CALENDAR, character, eve, saved, {"orders": orders})
            events += new
        # The sample's machines chose once, on Monday, except The-200.
        season, new = run_machines(season, CALENDAR, eve, saved, history, coin_seed="week-{week}")
        events += new
    season, new = settle(season, CALENDAR, bars, datetime(2026, 12, 19, tzinfo=UTC))
    return season, events + new, standings


def test_the_final_scores_are_the_ones_the_sample_printed(week):
    season, _, _ = week
    got = season.scores[-1]["season_score"]
    assert {c: [got[c], got[DUELS[c]]] for c in DUELS} == SAMPLE["scores"]
    assert SAMPLE["scores"]["yolo"] == [7.24, 4.98]  # the fixture still says so itself


def test_the_standings_during_the_week_are_the_sample_s_too(week):
    _, _, standings = week
    for morning, scores in SAMPLE["mid_scores"].items():
        got = standings[morning]
        assert {c: [got[c], got[DUELS[c]]] for c in DUELS} == scores


def test_every_trade_is_the_one_the_sample_logged(week):
    """Same names, same order, same prices: equal scores are not a coincidence."""
    _, events, _ = week
    for group, accounts in (("characters", {c: c for c in DUELS}), ("machines", DUELS)):
        for character, account in accounts.items():
            logged = [
                (line.split()[0], line.split(" at ")[1].split()[0].rstrip(","))
                for line in SAMPLE["trades"][group][character]
                if "BOUGHT" in line or "SOLD" in line or "PROTECTIVE" in line
            ]
            got = [
                (e["day"][5:], f"{e['price']:,.2f}")
                for e in events
                if e["kind"] == "fill" and e["account"] == account
            ]
            assert got == logged, character
            assert [e for e in events if e["kind"] == "refuse" and e["account"] == account] == []

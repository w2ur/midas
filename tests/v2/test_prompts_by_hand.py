"""What the characters read, on moving prices, against lines worked out by hand.

On flat prices and with one notebook for all, twelve facts could be wrong together and
no test saw it. Each assertion below fails for one of them: `prove_faults` breaks them.
Regression: 13fe3f24d.

The prices: everything costs 100, except
- NVIDIA, 110 from Wednesday 3 February;
- Procter & Gamble, split in two on Thursday 4 February, then 60 a share;
- Apple, 80 from Wednesday 3 February;
- bitcoin, bought at 100 on Tuesday 2 February and 110 from that evening;
- Tesla and bitcoin in the past: 80 one month before Monday 1 February, 50 three months before.
"""

from __future__ import annotations

from datetime import date

import pytest

from tests.v2.helpers import buy, evening, sell
from tests.v2.session_world import Stage
from v2.duel.cast import CHARACTERS

MONDAY, WEDNESDAY, FRIDAY, NEXT = date(2027, 2, 1), date(2027, 2, 3), date(2027, 2, 5), date(2027, 2, 8)
#: Tesla: 21 and 63 weekdays before the Monday (these prices know no holiday before the
#: season). Bitcoin: 30 and 90 days before Sunday, its last full day on Monday evening.
PAST = {"TSLA": (date(2027, 1, 1), date(2026, 11, 4)), "BTC-USD": (date(2027, 1, 1), date(2026, 11, 2))}
AIM = {"yolo": "eddie", "eddie": "yolo", "satoshi": "gold", "gold": "satoshi", "sharp": "frenchie",
       "frenchie": "pincher", "pincher": "sharp"}
ORDERS = {
    (MONDAY, "yolo"): [buy("NVDA", 900, 90)], (MONDAY, "eddie"): [buy("PG", 900, 90)],
    (MONDAY, "sharp"): [buy("AAPL", 900, 72)],
    (WEDNESDAY, "yolo"): [sell("NVDA")], (FRIDAY, "eddie"): [sell("PG")],
}


@pytest.fixture(scope="module")
def week(tmp_path_factory):
    """Four sessions; the prompts of each, and the stage."""
    stage = Stage(tmp_path_factory.mktemp("week"))
    world = stage.world
    world.level("NVDA", "02-03", 110)
    world.level("PG", "02-04", 60)
    world.splits[date(2027, 2, 4)] = {"PG": 2.0}
    world.level("AAPL", "02-03", 80)
    world.price("BTC-USD", "02-02", open=100, close=110)
    world.level("BTC-USD", "02-03", 110)
    for t, (month, quarter) in PAST.items():
        for d, p in ((month, 80.0), (quarter, 50.0)):
            world.changed[t, d] = dict(open=p, high=p, low=p, close=p)
    private = {"gold": ("See gold.com for the truth.", "I made 777 dollars.")}
    read = {}
    for s in (MONDAY, WEDNESDAY, FRIDAY, NEXT):
        for c, name in CHARACTERS.items():
            thought, notebook = private.get(c, (f"The thought of {name}.", f"The notebook of {name}."))
            stage.says[f"{c}:trade"] = {"orders": ORDERS.get((s, c), []), "private_thought": thought,
                                        "notebook": notebook}
            stage.says[f"{c}:post"] = {"text": f"The joke of {name}.", "target": CHARACTERS[AIM[c]]}
        stage.prompts.clear()
        assert stage.play(evening(s)).startswith("DONE")
        read[s] = dict(stage.prompts)
    return stage, read


def section(prompt, title):
    return prompt.split(f"{title}\n")[1].split("\n\n")[0]


YOURS = "WHAT HAPPENED TO YOUR ORDERS since the last session"


def test_a_holding_and_its_gain(week):
    # 900 / 100 = 9 shares, x 110 = 990; cash 10,000 - 900 - 1 = 9,099.
    text = week[1][WEDNESDAY]["yolo", "trade"]
    assert "YOUR BOOK: worth $10,089.00 in all, of which $9,099.00 in cash." in text
    assert "- NVIDIA (NVDA): worth $990.00 at 110.00, +10.00% since you bought it, protective sale at 90.00" in text


def test_a_holding_after_a_split(week):
    # 18 shares x 60 = 1,080, for 900 paid.
    text = week[1][FRIDAY]["eddie", "trade"]
    assert ("- Procter & Gamble (PG): worth $1,080.00 at 60.00, +20.00% since you bought it, "
            "protective sale at 45.00") in text


def test_each_reads_its_own_orders_and_their_gain(week):
    read = week[1]
    assert section(read[WEDNESDAY]["eddie", "trade"], YOURS) == (
        "Steady Eddie: bought $900.00 of Procter & Gamble (PG) at 100.00, fee $1.00")
    assert section(read[FRIDAY]["yolo", "trade"], YOURS) == (
        "YOLO Sapiens: sold $990.00 of NVIDIA (NVDA) at 110.00, fee $1.00, +10.00%")
    assert section(read[WEDNESDAY]["satoshi", "trade"], YOURS) == "Nothing."
    # The shares sold are not those bought: 1,080 for 900, and not 60 against 100.
    assert section(read[NEXT]["eddie", "trade"], YOURS) == (
        "Steady Eddie: sold $1,080.00 of Procter & Gamble (PG) at 60.00, fee $1.00, +20.00%")


def test_each_score_is_beside_the_one_of_its_own_machine(week):
    # The-200 put 99.5% in bitcoin at 100, fee 0.4%: 9,950 x 1.1 + 50 - 39.80 = 10,955.20.
    rows = section(week[1][WEDNESDAY]["satoshi", "trade"], "STANDINGS, since the start of the season").splitlines()
    assert rows[0].startswith("1. YOLO Sapiens: +0.89%, against its machine Momentum-3 ")
    assert "YOU, Satoshi: +0.00%, against its machine The-200 +9.55%, holds 0 names" in rows[1]
    # 9 Apples at 80: 720 + 9,099 = 9,819.
    assert rows[-1].startswith("7. Sharp Shooter: -1.81%, against its machine The Coin ")
    assert rows[-1].endswith(", holds 1 name")


def test_the_distances_of_a_protective_sale(week):
    assert "a protective sale price 2% to 30% below the last close" in week[1][MONDAY]["yolo", "trade"]


def test_the_changes_over_one_and_three_months(week):
    read = week[1][MONDAY]
    flat = "100.00, 100.00, 100.00, 100.00 | +25.0% | +100.0%"
    assert f"TSLA Tesla | {flat}" in read["yolo", "trade"]
    assert f"BTC-USD bitcoin | {flat}" in read["satoshi", "trade"]


def test_each_reads_its_own_notebook_and_no_other(week):
    for (c, kind), text in week[1][WEDNESDAY].items():
        if c in CHARACTERS and c != "gold":
            assert [n for n in CHARACTERS.values() if f"The notebook of {n}." in text] == [CHARACTERS[c]], kind


def test_a_private_text_is_checked_like_a_post(week):
    stage, read = week
    gold = stage.record(MONDAY)["characters"]["gold"]
    assert (gold["private_thought"], gold["notebook"]) == ("", "")
    assert [w.split(":")[0] for w in gold["withheld"]] == ["private_thought", "notebook"]
    assert section(read[WEDNESDAY]["gold", "trade"], "YOUR NOTEBOOK, which only you read") == "It is empty."


def test_the_winner_rewrites_the_loser_s_own_biography(week):
    stage, read = week
    # Eddie 9,099 + 1,080 = 10,179; Sharp Shooter 9,819.
    text = read[FRIDAY]["eddie", "bio"]
    assert "You came first of the seven in week 1, and Sharp Shooter came last." in text
    assert "Its biography today: « A stock picker with military manners." in text


def test_a_reply_answers_the_attack_and_sees_no_reply_of_today(week):
    stage, read = week
    for c, target in AIM.items():
        text = read[MONDAY][target, "reply"]
        assert section(text, "THEY WENT AFTER YOU") == f"{CHARACTERS[c]}: « The joke of {CHARACTERS[c]}. »"
        assert "(reply)" not in text
    said = {(p["kind"], p["by"]): p["to"] for p in stage.record(MONDAY)["posts"]}
    assert said == {("post", c): [t] for c, t in AIM.items()} | {("reply", t): [c] for c, t in AIM.items()}

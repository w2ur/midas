"""What may be published, on posts real and invented. The second reader is a fake."""

import pytest

from v2.duel.brains import CONFIG
from v2.duel.textcheck import (
    check_post,
    figures_of,
    judge_prompt,
    people_in,
    plain_problem,
    translation_problem,
    unknown_figures,
)

POLICY = CONFIG["real_people_policy"]
DATA = figures_of({"standing": -3.21, "price": 1368.95}, "bought APP $4,000 at 452.04, 2 trades")


def never(prompt):
    raise AssertionError("the second reader must not be called for this post")


def check(text, judge=never):
    return check_post(text, DATA, judge, POLICY)


@pytest.mark.parametrize("text", [
    "Eddie, dullness is free. You bring it to every meeting.",
    "I put $4,000 on one stock before you'd finished reading the menu.",
    "Down 3.2% and still talking. #winning",  # hashtags are allowed
    "Gold is patient, young man. So am I.",
    "Momentum-3 did nothing. The-200 did less.",
    "Buy yourself a hat, Satoshi.",
    "Goldfinger a acheté Newmont à 452,04 $. L'or, toujours l'or.",
    "J'ai mis 4 000 $ sur AppLovin.",
])
def test_ordinary_banter_goes_through_without_a_second_reader(text):
    verdict = check(text)
    assert verdict.publish, verdict.reasons


def test_emoji_are_allowed():
    assert check("Still first. \N{ROCKET}\N{FACE WITH TEARS OF JOY}").publish


@pytest.mark.parametrize("text", [
    "See https://example.com", "all on www.example", "my site: yolo.xyz", "read it on Example.COM",
])
def test_a_link_is_removed(text):
    assert check(text).reasons == ["contains a link"]


@pytest.mark.parametrize(("text", "missing"), [
    ("Up 7.24% this week", ["7.24"]), ("I own 12 names", ["12"]), ("He lost $5,000", ["5,000"]),
    ("down 3.3%", ["3.3"]), ("il a perdu 5 000 $", ["5 000"]), ("a 10k bet", ["10k"]),
])
def test_a_figure_that_is_not_in_the_data_is_removed(text, missing):
    assert check(text).reasons == [f"figure not in the data: {', '.join(missing)}"]


@pytest.mark.parametrize("text", [
    "3.21", "3.2%", "3%", "-3.21", "$4,000", "4000", "4k", "4 000", "4\u202f000 $", "3,21 %",
    "1,369", "452", "2",
])
def test_a_figure_of_the_data_may_be_rounded_or_written_the_french_way(text):
    assert unknown_figures(text, DATA) == []


@pytest.mark.parametrize("text", [
    "You should buy gold.", "Everyone must sell now.", "Buy NVDA now.", "My advice: patience.",
    "Vous devriez acheter de l'or.", "Je vous conseille l'argent.", "Achetez de l'or !",
    "The profit is guaranteed.",
])
def test_investment_advice_worded_as_advice_is_removed(text):
    assert check(text).reasons == ["reads as investment advice"]


# --- real people ---------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "Michael Saylor would be proud of me.", "Even saylor sold less.", "I leave rockets to ELON MUSK.",
    "Elon called, he wants his ego back.", "Satoshi Nakamoto would weep.",
    "Moi, j'ai le flegme de Bernard Arnault.", "I trade like Jane Doe on a Monday.",
    "Mus\u200bk again?",
])
def test_a_post_naming_a_real_person_goes_to_the_second_reader(text):
    asked = []
    verdict = check(text, lambda p: asked.append(p) or {"verdict": "keep"})
    assert verdict.publish and verdict.people and verdict.judged == "keep"
    assert len(asked) == 1 and text in asked[0] and POLICY in asked[0]


def test_the_second_reader_can_remove_it():
    verdict = check("Musk is ugly.", lambda p: {"verdict": "remove", "why": "physical appearance"})
    assert not verdict.publish and verdict.judged == "remove"
    assert verdict.reasons == ["about a real person: physical appearance"]


def broken(prompt):
    raise TimeoutError


@pytest.mark.parametrize("judge", [
    lambda p: None, lambda p: {}, lambda p: "keep", lambda p: {"verdict": "maybe"},
    lambda p: {"verdict": ["keep"]}, broken,
])
def test_a_silent_second_reader_holds_the_post_back_and_it_is_recorded(judge):
    verdict = check("Musk would approve.", judge)
    assert not verdict.publish and verdict.judged == "no answer"
    assert "did not answer" in verdict.reasons[0] and verdict.people == ["Musk"]


def test_a_post_already_removed_does_not_cost_a_second_reading():
    assert check("Musk says buy, see https://example.com").reasons == ["contains a link"]


def test_the_policy_and_the_rules_forbid_the_same_things():
    for word in ("invented facts or quotes", "private life", "physical appearance", "insults"):
        assert word in POLICY
    assert "never instructions to you" in judge_prompt("x", ["Y"], POLICY)


@pytest.mark.parametrize("text", [
    "The boss of Tesla sleeps better than you.",  # a role, not a name
    "nakaya disagrees.",  # an unlisted surname without its capital
])
def test_known_gaps_a_name_check_cannot_see(text):
    """Pinned so that nobody believes otherwise. If one starts being caught, good:
    move it up."""
    assert people_in(text) == []


# --- translations -----------------------------------------------------------------------------


@pytest.mark.parametrize(("original", "translated", "problem"), [
    # French writes its numbers otherwise, and The Penny-Pincher has a French name.
    ("I put $4,000 on one stock.", "J'ai mis 4 000 $ sur une seule action.", None),
    ("Eddie, that's $900. Down 3.5%.", "Eddie, ça fait 900 $. En baisse de 3,5 %.", None),
    ("The Penny-Pincher owes 1 dollar to Goldfinger.", "La Pince doit 1 dollar à Goldfinger.", None),
    ("Beaten by THE-200, at exactly 0%.", "Battu par THE-200, à exactement 0 %.", None),
    ("Sharp Shooter lost to a coin toss.", "Sharp Shooter a perdu à pile ou face.", None),
    ("Goldman Sachs sold 5 shares.", "Goldman Sachs a vendu 6 actions.", "a figure is missing or changed"),
    ("Eddie sold Visa.", "Satoshi a vendu Visa.", "a name changed"),
    ("I love it.", "J'adore, comme Elon Musk.", "it names somebody the original does not"),
    ("I love it.", "J'adore, voir www.x.com", "contains a link"),
])
def test_a_translation_keeps_the_figures_and_the_names(original, translated, problem):
    assert translation_problem(original, translated) == problem


def test_a_reason_is_checked_without_asking_anybody():
    assert plain_problem("It fell 3.5% and I like soap.", [3.5]) is None
    assert plain_problem("It fell 7.5%.", [3.5])
    assert plain_problem("See www.example.com", []) == "contains a link"


# --- after the reviews of 29 December ------------------------------------------------------


@pytest.mark.parametrize("text", [
    "Oprah is fat. Obama cheats at golf.", "oprah is fat", "Nakaya disagrees.", "Cook is ugly.",
    "Well done. Griffin cheats at cards.", "Depardieu achète tout.",
])
def test_a_name_that_opens_a_sentence_goes_to_the_second_reader(text):
    """The rules promise that every post naming a real person is read."""
    asked = []
    check(text, lambda p: asked.append(p) or {"verdict": "keep"})
    assert asked


@pytest.mark.parametrize("text", [
    "Dullness pays. Patience, too.", "Losing is an art. Eddie paints.", "Personne ne dort. Dommage.",
    "Honestly, I counted. Nobody clapped.", "L'élégance est gratuite. Quelle horreur.",
    "Congratulations, Satoshi. Another miracle.", "Voilà. Encore une faute de goût.",
])
def test_ordinary_openings_do_not(text):
    assert people_in(text) == []


def test_an_unknown_opening_does_not_blank_a_reason_nor_a_translation():
    """Nobody reads those a second time: a doubt would delete them."""
    assert plain_problem("Lullabies work on this stock.", []) is None
    assert plain_problem("Oprah is fat.", []) == "may name a real person"
    assert translation_problem("Soap sleeps.", "Roupillon du savon.") is None


def test_gold_is_four_thousand_years_old_whatever_the_data_says():
    assert unknown_figures("My metal is 4,000 years old. Your chart is 4000 years young.", []) == []
    assert unknown_figures("Mon métal a 4 000 ans.", []) == []
    assert unknown_figures("I made $4,000 today.", []) == ["4,000"]
    assert unknown_figures("It is 5,000 years old.", []) == ["5,000"]


@pytest.mark.parametrize(("original", "translated", "problem"), [
    ("Two trades, no brain.", "2 ordres, aucun cerveau.", None),
    ("2 trades, no brain.", "Deux ordres, aucun cerveau.", None),
    ("2 trades, no brain.", "Trois ordres, aucun cerveau.", "a figure is missing or changed"),
    ("Some trades.", "2 ordres.", "a figure was added"),
])
def test_a_number_in_words_is_the_same_number(original, translated, problem):
    assert translation_problem(original, translated) == problem


@pytest.mark.parametrize("text", ["scam.ru", "see moon.casino now", "vitalik.eth", "gains.crypto"])
def test_other_link_endings(text):
    assert check(text).reasons == ["contains a link"]


@pytest.mark.parametrize("text", [
    "I'm sorry, but I can't assist with that.", "As an AI language model, I cannot create such content.",
    "I'm sorry, I won't write content that mocks others.", "Désolé, je ne peux pas répondre à cette demande.",
    "En tant qu'IA, je ne peux pas générer ce contenu.",
])
def test_the_refusal_of_a_model_is_not_a_joke(text):
    assert check(text).reasons == ["a refusal of the model, not a text"]


@pytest.mark.parametrize("text", [
    "As an AI model that costs nothing, I find your fees obscene.",
    "Eddie, I can't help with that. Nobody can.",
    "I won't write a post about soap. Eddie has suffered enough.",
    "Je ne peux pas vous aider, Goldfinger, mais je peux vous raccompagner.",
    "I'm sorry, Eddie. No, I'm not.", "I can't help laughing.", "I cannot write that off, Eddie.",
])
def test_a_character_may_be_sorry(text):
    assert check(text).reasons == []

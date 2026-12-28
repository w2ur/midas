"""The defects an independent review reproduced on 28 December 2026: text.

Regression: 93231f925 (the first version of season 2). See each test.
"""


import pytest

from v2.duel.textcheck import check_post, people_in, unknown_figures

# --- 4. real people, however they are written ---------------------------------------


@pytest.mark.parametrize("text", [
    "ELON is ugly.", "elon is a liar, he told me so", "@elonmusk is ugly.", "Ask @somebody.",
    "JEROME should retire, he is bald", "Walt Disney hated his children.", "MARK ZUCKERBERG again",
    "KEN GRIFFIN is ugly", "Even KEN GRIFFIN is ugly", "#ElonMusk", "#elonmusk", "ElonMusk again",
    "Roy Disney hated it.", "JANE DOE again", "vitalik knows", "Larry owns Oracle.",
])
def test_every_spelling_of_a_name_reaches_the_second_reader(text):
    assert people_in(text)


@pytest.mark.parametrize("text", [
    "I DID NOT LOSE. NEVER.", "THE COIN DID NOTHING. NO OPINION.", "NVDA and AMD, all in.",
    "Mark my words, young man.", "#winning #ToTheMoon \N{ROCKET}", "Buying Disney again, Eddie?",
    "BTC-USD beats GLD.", "YOLO SAPIENS WINS AGAIN", "My bill is 2 dollars.",
])
def test_shouting_and_company_names_do_not(text):
    assert people_in(text) == []


# --- 8 and 9. links, advice, figures --------------------------------------------------------


def never(prompt):
    raise AssertionError("not for the second reader")


@pytest.mark.parametrize("text", [
    "Buy $NVDA now!", "Everyone, buy NVDA.", "Please buy NVDA.", "You should really buy NVDA.",
    "Achetez de l’or !", "You can’t lose with NVDA", "Vous devriez vraiment acheter NVDA",
    "N'achetez pas", "Vendez tout, vendez vos Tesla !", "Buy the whole gold shelf",
    "Folks, now sell your Tesla.", "Tu devrais vite vendre.",
])
def test_advice_in_other_clothes(text):
    assert check_post(text, [], never, "").reasons == ["reads as investment advice"]


@pytest.mark.parametrize("text", [
    "People buy gold when they are scared.", "Satoshi, buy yourself a hat.", "I buy gold. He buys air.",
    "You should hold your tongue.", "Achetez-vous un chapeau, Eddie.", "Vous vendez trop vite.",
])
def test_a_joke_about_buying_is_not_advice(text):
    assert check_post(text, [], never, "").reasons == []


@pytest.mark.parametrize("text", [
    "youtu.be/abc", "watch twitch.tv/yolo", "pump.fun/coin", "site.de/x", "//evil.shop", "bbc.co.uk",
    "mystuff.zz/page",
])
def test_links_without_http(text):
    assert check_post(text, [], never, "").reasons == ["contains a link"]


def test_ordinary_punctuation_is_not_a_link():
    assert check_post("Win/lose, he said.No matter. And/or not...", [], never, "").publish


@pytest.mark.parametrize("text", [
    "I made $3 million this week", "I made $3 billion", "J'ai gagné 3 millions", "3bn in fees",
    "3 milliards", "Up .5% today", "I am up ½ of it", "3 thousand", "3 mille",
])
def test_figures_with_words_or_without_a_zero(text):
    known = [3, 5, 2, 1]
    assert unknown_figures(text, known)


def test_the_same_spellings_pass_when_the_data_says_so():
    assert unknown_figures("3 thousand, .5%, ½, 3 mille, 4k", [3000, 0.5, 4000]) == []

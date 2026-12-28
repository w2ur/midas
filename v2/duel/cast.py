"""Who plays, and what each may buy. A test holds this file to `v2/RULES.md`."""

from __future__ import annotations

YOLO = {
    "NVDA": "NVIDIA", "AMD": "AMD", "TSLA": "Tesla", "PLTR": "Palantir",
    "COIN": "Coinbase", "MSTR": "Strategy", "SMCI": "Super Micro Computer",
    "AVGO": "Broadcom", "MU": "Micron", "ARM": "Arm", "CRWD": "CrowdStrike",
    "HOOD": "Robinhood", "APP": "AppLovin", "SHOP": "Shopify", "NFLX": "Netflix",
    "META": "Meta", "RKLB": "Rocket Lab", "UBER": "Uber",
}
EDDIE = {
    "PG": "Procter & Gamble", "KO": "Coca-Cola", "PEP": "PepsiCo",
    "JNJ": "Johnson & Johnson", "WMT": "Walmart", "COST": "Costco",
    "MCD": "McDonald's", "ABT": "Abbott", "CB": "Chubb",
    "BRK-B": "Berkshire Hathaway", "V": "Visa", "MA": "Mastercard",
    "UNH": "UnitedHealth", "LMT": "Lockheed Martin", "NEE": "NextEra Energy",
    "DUK": "Duke Energy", "MRK": "Merck", "XOM": "ExxonMobil",
}
SATOSHI = {
    "BTC-USD": "bitcoin", "ETH-USD": "ether", "SOL-USD": "Solana", "XRP-USD": "XRP",
    "ADA-USD": "Cardano", "AVAX-USD": "Avalanche", "LINK-USD": "Chainlink",
    "LTC-USD": "Litecoin",
}
GOLD = {
    "GLD": "SPDR Gold Shares", "SLV": "iShares Silver Trust", "NEM": "Newmont",
    "FCX": "Freeport-McMoRan", "USO": "United States Oil Fund",
}
SHARP = {
    "AAPL": "Apple", "MSFT": "Microsoft", "GOOGL": "Alphabet", "AMZN": "Amazon",
    "ORCL": "Oracle", "CRM": "Salesforce", "ADBE": "Adobe", "INTU": "Intuit",
    "JPM": "JPMorgan Chase", "GS": "Goldman Sachs", "BAC": "Bank of America",
    "HD": "Home Depot", "CAT": "Caterpillar", "GE": "GE Aerospace", "RTX": "RTX",
    "LLY": "Eli Lilly", "ISRG": "Intuitive Surgical", "DIS": "Disney", "BA": "Boeing",
    "CVX": "Chevron",
}

#: ticker -> name, in the printed order. 69 names: nobody may buy anything else.
COMPANIES: dict[str, str] = {**YOLO, **EDDIE, **SATOSHI, **GOLD, **SHARP}
UNIVERSE: tuple[str, ...] = tuple(COMPANIES)

#: character id -> display name, in the speaking order of the first session.
CHARACTERS: dict[str, str] = {
    "yolo": "YOLO Sapiens",
    "eddie": "Steady Eddie",
    "satoshi": "Satoshi",
    "gold": "Goldfinger",
    "sharp": "Sharp Shooter",
    "frenchie": "The Frenchie",
    "pincher": "The Penny-Pincher",
}
MACHINES: dict[str, str] = {
    "momentum-3": "Momentum-3",
    "buy-and-forget": "Buy-and-Forget",
    "the-200": "The-200",
    "equal-parts": "Equal-Parts",
    "the-coin": "The Coin",
}
#: character id -> the machine it fights.
DUELS: dict[str, str] = {
    "yolo": "momentum-3",
    "eddie": "buy-and-forget",
    "satoshi": "the-200",
    "gold": "equal-parts",
    "sharp": "the-coin",
}
_DUEL_LISTS = {
    "yolo": tuple(YOLO), "eddie": tuple(EDDIE), "satoshi": tuple(SATOSHI),
    "gold": tuple(GOLD), "sharp": tuple(SHARP),
}
#: account id (character or machine) -> what it may buy.
LISTS: dict[str, tuple[str, ...]] = {
    **_DUEL_LISTS,
    **{DUELS[c]: names for c, names in _DUEL_LISTS.items()},
    "frenchie": UNIVERSE,
    "pincher": UNIVERSE,
}
ACCOUNTS: tuple[str, ...] = (*CHARACTERS, *MACHINES)


def is_crypto(ticker: str) -> bool:
    return ticker.endswith("-USD")

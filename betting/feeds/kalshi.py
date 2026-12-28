"""Kalshi game-winner prices. Public data, no key needed."""
from collections import defaultdict
from datetime import datetime

from .common import DRAW, MAX_SPREAD, Listing, exchange_odds
from .http import get_json

URL = "https://api.elections.kalshi.com/trade-api/v2/markets"
FEE_RATE = 0.07


def parse(markets: list[dict], outcomes: int = 2, by_name: bool = False) -> list[Listing]:
    """`by_name` keys prices by team name instead of the ticker's team code."""
    games: dict[str, dict[str, float]] = defaultdict(dict)
    for m in markets:
        bid, ask = float(m["yes_bid_dollars"]), float(m["yes_ask_dollars"])
        if 0 < bid < ask < 1 and ask - bid <= MAX_SPREAD:
            code = m["ticker"].rsplit("-", 1)[1]
            name = DRAW if code == "TIE" else m["yes_sub_title"] if by_name else code
            games[m["event_ticker"]][name] = exchange_odds(ask, FEE_RATE)
    # event ticker: KXNHLGAME-26DEC27DALMTL
    return [Listing("kalshi", datetime.strptime(t.split("-")[1][:7], "%y%b%d").date(), odds)
            for t, odds in games.items() if len(odds) == outcomes]


def fetch(series: str, outcomes: int = 2, by_name: bool = False) -> list[Listing]:
    markets, cursor = [], ""
    while True:
        page = get_json(URL, {"series_ticker": series, "status": "open", "limit": 200, "cursor": cursor})
        markets += page["markets"]
        cursor = page.get("cursor")
        if not cursor:
            return parse(markets, outcomes, by_name)

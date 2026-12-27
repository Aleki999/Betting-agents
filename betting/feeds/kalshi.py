"""Kalshi game-winner prices. Public data, no key needed."""
from collections import defaultdict
from datetime import datetime

from .common import MAX_SPREAD, Listing, exchange_odds
from .http import get_json

URL = "https://api.elections.kalshi.com/trade-api/v2/markets"
FEE_RATE = 0.07


def parse(markets: list[dict]) -> list[Listing]:
    games: dict[str, dict[str, float]] = defaultdict(dict)
    for m in markets:
        bid, ask = float(m["yes_bid_dollars"]), float(m["yes_ask_dollars"])
        if 0 < bid < ask < 1 and ask - bid <= MAX_SPREAD:
            games[m["event_ticker"]][m["ticker"].rsplit("-", 1)[1]] = exchange_odds(ask, FEE_RATE)
    # event ticker: KXNHLGAME-26DEC27DALMTL
    return [Listing("kalshi", datetime.strptime(t.split("-")[1][:7], "%y%b%d").date(), odds)
            for t, odds in games.items() if len(odds) == 2]


def fetch(series: str) -> list[Listing]:
    markets, cursor = [], ""
    while True:
        page = get_json(URL, {"series_ticker": series, "status": "open", "limit": 200, "cursor": cursor})
        markets += page["markets"]
        cursor = page.get("cursor")
        if not cursor:
            return parse(markets)

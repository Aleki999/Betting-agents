"""Polymarket moneyline prices. Public data, no key needed."""
import json
from datetime import date

from .common import DRAW, MAX_SPREAD, Listing, exchange_odds
from .http import get_json

URL = "https://gamma-api.polymarket.com/events"


def both_sides(m: dict) -> tuple[float, float] | None:
    """Odds of a winner market's first and second outcome, or None if it is closed or too thin."""
    bid, ask = m.get("bestBid"), m.get("bestAsk")
    if (m.get("sportsMarketType") != "moneyline" or not m.get("acceptingOrders") or not bid or not ask
            or not 0 < bid < ask < 1 or ask - bid > MAX_SPREAD or len(json.loads(m["outcomes"])) != 2):
        return None
    fee = m["feeSchedule"]["rate"] if m.get("feesEnabled") and m.get("feeSchedule") else 0
    return exchange_odds(ask, fee), exchange_odds(1 - bid, fee)


def parse(events: list[dict]) -> list[Listing]:
    out = []
    for e in events:
        three_way: dict[str, float] = {}
        for m in e.get("markets", []):
            odds = both_sides(m)
            if not odds or not e.get("eventDate"):
                continue
            names = json.loads(m["outcomes"])
            if names == ["Yes", "No"]:  # soccer: one market each for home, draw and away
                title = m["groupItemTitle"]
                three_way[DRAW if title.startswith("Draw") else title] = odds[0]
                continue
            out.append(Listing("polymarket", date.fromisoformat(e["eventDate"]), dict(zip(names, odds))))
        if len(three_way) == 3 and DRAW in three_way:
            out.append(Listing("polymarket", date.fromisoformat(e["eventDate"]), three_way))
    return out


def fetch(tag: str) -> list[Listing]:
    return parse(get_json(URL, {"tag_slug": tag, "closed": "false", "order": "startTime",
                                "ascending": "true", "limit": 100}))

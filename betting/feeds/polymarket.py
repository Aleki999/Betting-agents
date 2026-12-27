"""Polymarket moneyline prices. Public data, no key needed."""
import json
from datetime import date

from .common import MAX_SPREAD, Listing, exchange_odds
from .http import get_json

URL = "https://gamma-api.polymarket.com/events"


def parse(events: list[dict]) -> list[Listing]:
    out = []
    for e in events:
        for m in e.get("markets", []):
            bid, ask = m.get("bestBid"), m.get("bestAsk")
            if (m.get("sportsMarketType") != "moneyline" or not m.get("acceptingOrders")
                    or not e.get("eventDate") or not bid or not ask
                    or not 0 < bid < ask < 1 or ask - bid > MAX_SPREAD):
                continue
            names = json.loads(m["outcomes"])
            if len(names) != 2:
                continue
            fee = m["feeSchedule"]["rate"] if m.get("feesEnabled") and m.get("feeSchedule") else 0
            out.append(Listing("polymarket", date.fromisoformat(e["eventDate"]), {
                names[0]: exchange_odds(ask, fee), names[1]: exchange_odds(1 - bid, fee)}))
    return out


def fetch(tag: str) -> list[Listing]:
    return parse(get_json(URL, {"tag_slug": tag, "closed": "false", "order": "startTime",
                                "ascending": "true", "limit": 50}))

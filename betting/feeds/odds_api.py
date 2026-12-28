"""Sportsbook moneylines from The Odds API. Costs one credit per region per call."""
from datetime import datetime

from ..store import LOCAL
from .common import DRAW, Listing
from .http import get_json

URL = "https://api.the-odds-api.com/v4/sports/{sport}/odds"


def parse(events: list[dict]) -> list[Listing]:
    return [Listing(b["key"], datetime.fromisoformat(e["commence_time"]).astimezone(LOCAL).date(),
                    {DRAW if o["name"] == "Draw" else o["name"]: float(o["price"]) for o in m["outcomes"]})
            for e in events for b in e["bookmakers"] for m in b["markets"] if m["key"] == "h2h"]


def fetch(api_key: str, sport: str, regions: list[str]) -> list[Listing]:
    return parse(get_json(URL.format(sport=sport), {
        "apiKey": api_key, "regions": ",".join(regions), "markets": "h2h", "oddsFormat": "decimal"}))

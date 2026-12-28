"""NFL: prices and results only, for comparing sportsbooks. It has no prediction model."""
from pathlib import Path

from ..feeds import kalshi, odds_api, polymarket
from ..feeds.common import attach, gather
from ..models import Event, Quote
from .espn_agent import EspnAgent

# city as Kalshi writes it, nickname as Polymarket writes it
TEAMS = {
    "Arizona": "Cardinals", "Atlanta": "Falcons", "Baltimore": "Ravens", "Buffalo": "Bills",
    "Carolina": "Panthers", "Chicago": "Bears", "Cincinnati": "Bengals", "Cleveland": "Browns",
    "Dallas": "Cowboys", "Denver": "Broncos", "Detroit": "Lions", "Green Bay": "Packers",
    "Houston": "Texans", "Indianapolis": "Colts", "Jacksonville": "Jaguars", "Kansas City": "Chiefs",
    "Las Vegas": "Raiders", "Los Angeles C": "Chargers", "Los Angeles R": "Rams", "Miami": "Dolphins",
    "Minnesota": "Vikings", "New England": "Patriots", "New Orleans": "Saints", "New York G": "Giants",
    "New York J": "Jets", "Philadelphia": "Eagles", "Pittsburgh": "Steelers", "San Francisco": "49ers",
    "Seattle": "Seahawks", "Tampa Bay": "Buccaneers", "Tennessee": "Titans", "Washington": "Commanders",
}
_NICKNAMES = set(TEAMS.values())


def team(name: str) -> str | None:
    last = name.split()[-1] if name.split() else ""
    return last if last in _NICKNAMES else TEAMS.get(name)


class NFLAgent(EspnAgent):
    key = "nfl"
    predicts = False
    hours = 36.0
    leagues = {"": "football/nfl"}

    def __init__(self, db_path: str | Path, odds_key: str | None = None,
                 regions: list[str] | None = None, paid: set[str] | None = None):
        self.odds_key, self.regions = odds_key, regions or ["ca"]
        self.has_paid = bool(odds_key) and (paid is None or "nfl" in paid)

    def quotes(self, events: list[Event], paid: bool = True) -> tuple[dict[str, list[Quote]], list[str]]:
        sources = [lambda: kalshi.fetch("KXNFLGAME", by_name=True), lambda: polymarket.fetch("nfl")]
        if paid and self.has_paid:
            sources.append(lambda: odds_api.fetch(self.odds_key, "americanfootball_nfl", self.regions))
        listings, warnings = gather(sources)
        return attach(events, listings, team), warnings

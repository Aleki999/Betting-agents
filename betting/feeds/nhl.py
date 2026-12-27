"""Schedule and results from the NHL's public web API."""
from dataclasses import dataclass
from datetime import date, datetime

from ..nhl_players import Goalie, Lineup, Skater
from ..nhl_types import Game
from .http import get_json

URL = "https://api-web.nhle.com/v1"
FINAL = {"FINAL", "OFF"}
COUNTED = {2, 3}  # regular season and playoffs


@dataclass(frozen=True)
class Scheduled:
    id: int
    start: datetime
    home: str
    away: str


def parse_schedule(data: dict) -> list[Scheduled]:
    return [Scheduled(g["id"], datetime.fromisoformat(g["startTimeUTC"]),
                      g["homeTeam"]["abbrev"], g["awayTeam"]["abbrev"])
            for d in data["gameWeek"] for g in d["games"]
            if g["gameType"] in COUNTED and g["gameScheduleState"] == "OK"]


def parse_results(data: dict) -> list[Game]:
    return [Game(g["id"], g["season"], date.fromisoformat(g["gameDate"]),
                 g["homeTeam"]["abbrev"], g["awayTeam"]["abbrev"],
                 g["homeTeam"]["score"], g["awayTeam"]["score"],
                 g["homeTeam"].get("sog", 0), g["awayTeam"].get("sog", 0))
            for g in data["games"] if g["gameType"] in COUNTED and g["gameState"] in FINAL]


def parse_lineups(data: dict) -> tuple[Lineup, Lineup] | None:
    """Home and away players who dressed, or None when the box score is not filled in."""
    sides = data.get("playerByGameStats")
    if not sides:
        return None

    def side(name: str) -> Lineup:
        t = sides[name]
        return Lineup(
            tuple(Goalie(g["playerId"], bool(g.get("starter")), g.get("shotsAgainst", 0),
                         g.get("saves", 0), g.get("name", {}).get("default", ""))
                  for g in t["goalies"]),
            tuple(Skater(p["playerId"], pos, p.get("goals", 0), p.get("assists", 0), p.get("sog", 0))
                  for group, pos in (("forwards", "F"), ("defense", "D")) for p in t[group]))
    return side("homeTeam"), side("awayTeam")


def fetch_boxscore(game_id: int) -> dict:
    return get_json(f"{URL}/gamecenter/{game_id}/boxscore")


def fetch_schedule(day: date) -> dict:
    return get_json(f"{URL}/schedule/{day}")


def fetch_score(day: date) -> dict:
    return get_json(f"{URL}/score/{day}")

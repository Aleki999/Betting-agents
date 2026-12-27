"""Schedule and results from the NHL's public web API."""
from dataclasses import dataclass
from datetime import date, datetime

from ..nhl_model import Game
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


def fetch_schedule(day: date) -> dict:
    return get_json(f"{URL}/schedule/{day}")


def fetch_score(day: date) -> dict:
    return get_json(f"{URL}/score/{day}")

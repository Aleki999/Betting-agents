"""Schedules and scores from ESPN's public scoreboard. One request per league and day."""
from dataclasses import dataclass
from datetime import date, datetime

from .http import get_json

URL = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard"
OFF = {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"}


@dataclass(frozen=True)
class Game:
    id: str
    start: datetime
    home: str
    away: str
    done: bool
    off: bool  # postponed, cancelled or abandoned
    home_score: int
    away_score: int


def parse(data: dict) -> list[Game]:
    out = []
    for e in data["events"]:
        side = {t["homeAway"]: t for t in e["competitions"][0]["competitors"]}
        status = e["status"]["type"]
        off = status["name"] in OFF
        out.append(Game(e["id"], datetime.fromisoformat(e["date"]),
                        side["home"]["team"]["displayName"], side["away"]["team"]["displayName"],
                        bool(status["completed"]) and not off, off,
                        int(side["home"].get("score") or 0), int(side["away"].get("score") or 0)))
    return out


def fetch(path: str, day: date) -> dict:
    """`path` is like "soccer/eng.1"; `day` is a US Eastern calendar day."""
    return get_json(URL.format(path=path), {"dates": f"{day:%Y%m%d}"})

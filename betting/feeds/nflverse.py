"""Every NFL game since 1999 with closing odds, rest days and quarterbacks, from the nflverse project."""
import csv
import io
from datetime import date

from ..nfl_model import Game
from .http import get_text

URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
# Clubs keep one name through moves and renames.
TEAMS = {
    "ARI": "Cardinals", "ATL": "Falcons", "BAL": "Ravens", "BUF": "Bills", "CAR": "Panthers", "CHI": "Bears",
    "CIN": "Bengals", "CLE": "Browns", "DAL": "Cowboys", "DEN": "Broncos", "DET": "Lions", "GB": "Packers",
    "HOU": "Texans", "IND": "Colts", "JAX": "Jaguars", "KC": "Chiefs", "LA": "Rams", "STL": "Rams",
    "LAC": "Chargers", "SD": "Chargers", "LV": "Raiders", "OAK": "Raiders", "MIA": "Dolphins", "MIN": "Vikings",
    "NE": "Patriots", "NO": "Saints", "NYG": "Giants", "NYJ": "Jets", "PHI": "Eagles", "PIT": "Steelers",
    "SEA": "Seahawks", "SF": "49ers", "TB": "Buccaneers", "TEN": "Titans", "WAS": "Commanders",
}


def _decimal(american: str) -> float:
    x = float(american)
    return 1 + (x / 100 if x > 0 else 100 / -x)


def parse(text: str) -> list[Game]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r["home_team"] not in TEAMS or r["away_team"] not in TEAMS:
            continue
        played = r["home_score"] and r["away_score"]
        prices = r["home_moneyline"], r["away_moneyline"]
        out.append(Game(
            r["game_id"], r["espn"], int(r["season"]), date.fromisoformat(r["gameday"]),
            TEAMS[r["home_team"]], TEAMS[r["away_team"]],
            int(r["home_score"]) - int(r["away_score"]) if played else None, r["location"] == "Neutral",
            r["home_qb_id"], r["away_qb_id"], r["home_qb_name"], r["away_qb_name"],
            int(r["home_rest"] or 7), int(r["away_rest"] or 7), tuple(map(_decimal, prices)) if all(prices) else None))
    return out


def fetch() -> str:
    return get_text(URL)

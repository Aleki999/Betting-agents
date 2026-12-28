"""Past soccer results, shots on target and closing odds from football-data.co.uk."""
import csv
import io
from datetime import date, datetime

from ..names import club
from ..soccer_model import Match
from .http import get_text

URL = "https://football-data.co.uk/mmz4281/{season}/{code}.csv"
# Closing prices, sharpest first: Pinnacle, Betfair Exchange, average of all books.
CLOSING = (("PSCH", "PSCD", "PSCA"), ("BFECH", "BFECD", "BFECA"), ("AvgCH", "AvgCD", "AvgCA"))


def _day(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y" if len(text) == 10 else "%d/%m/%y").date()


def _close(row: dict) -> tuple[float, float, float] | None:
    for columns in CLOSING:
        try:
            odds = tuple(float(row[c]) for c in columns)
        except (KeyError, TypeError, ValueError):
            continue
        if all(o > 1 for o in odds):
            return odds
    return None


def parse(text: str, league: str, season: int) -> list[Match]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if not r.get("Date") or not r.get("FTHG") or not r.get("FTAG"):
            continue
        shots = [int(float(r[c])) if r.get(c) else None for c in ("HST", "AST")]
        out.append(Match(league, season, _day(r["Date"]), club(r["HomeTeam"]), club(r["AwayTeam"]),
                         int(float(r["FTHG"])), int(float(r["FTAG"])), *shots, _close(r)))
    return out


def fetch(code: str, season: int) -> str:
    """`season` is the starting year."""
    return get_text(URL.format(season=f"{season % 100:02d}{(season + 1) % 100:02d}", code=code))

"""NFL agent: team and quarterback ratings, and moneyline prices."""
import sqlite3
from dataclasses import astuple
from datetime import date, timedelta
from pathlib import Path

from ..feeds import kalshi, nflverse, odds_api, polymarket
from ..feeds.common import attach, gather
from ..models import Event, Probs, Quote
from ..nfl_model import MAX_REST, Game, NFLModel, train
from ..store import LOCAL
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
MIN_GAMES = 500
TABLE = """CREATE TABLE IF NOT EXISTS nfl_games(
  id TEXT PRIMARY KEY, espn TEXT, season INTEGER, date TEXT, home TEXT, away TEXT, margin INTEGER, neutral INTEGER,
  home_qb TEXT, away_qb TEXT, home_qb_name TEXT, away_qb_name TEXT, home_rest INTEGER, away_rest INTEGER,
  close_home REAL, close_away REAL)"""
_NICKNAMES = set(TEAMS.values())


def team(name: str) -> str | None:
    last = name.split()[-1] if name.split() else ""
    return last if last in _NICKNAMES else TEAMS.get(name)


class NFLAgent(EspnAgent):
    key = "nfl"
    hours = 24.0  # London games start before the daily run
    leagues = {"": "football/nfl"}

    def __init__(self, db_path: str | Path, odds_key: str | None = None,
                 regions: list[str] | None = None, paid: set[str] | None = None):
        self.odds_key, self.regions = odds_key, regions or ["ca"]
        self.has_paid = bool(odds_key) and (paid is None or "nfl" in paid)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=300)
        self.db.execute(TABLE)
        self._model: NFLModel | None = None
        self._games: list[Game] | None = None

    # past and scheduled games
    def backfill(self) -> int:
        """Store every game since 1999, with results and expected quarterbacks. One small download."""
        games = nflverse.parse(nflverse.fetch())
        with self.db:
            self.db.executemany(f"INSERT OR REPLACE INTO nfl_games VALUES({','.join('?' * 16)})", [
                (g.id, g.espn, g.season, g.date.isoformat(), *astuple(g)[4:14], *(g.close or (None, None)))
                for g in games])
        self._model = self._games = None
        return sum(g.margin is not None for g in games)

    def refresh(self, today: date) -> None:
        self.backfill()

    def games(self) -> list[Game]:
        if self._games is None:
            self._games = [Game(*r[:3], date.fromisoformat(r[3]), *r[4:7], bool(r[7]), *r[8:14],
                                None if r[14] is None else (r[14], r[15]))
                           for r in self.db.execute("SELECT * FROM nfl_games ORDER BY date, id")]
        return self._games

    def ready(self) -> bool:
        return self.db.execute(
            "SELECT COUNT(*) FROM nfl_games WHERE margin IS NOT NULL").fetchone()[0] >= MIN_GAMES

    @property
    def model(self) -> NFLModel:
        if self._model is None:
            played = [g for g in self.games() if g.margin is not None]
            self._model = train(played, played[-1].date + timedelta(days=1))
        return self._model

    def _game(self, event: Event) -> Game:
        """The scheduled game. Quarterbacks not listed yet are taken from each team's last game."""
        home, away, day = team(event.home), team(event.away), event.start.astimezone(LOCAL).date()
        espn = event.id.split(":")[1]
        listed = next((g for g in self.games() if g.espn == espn), None)

        def side(name: str, qb: str, qb_name: str) -> tuple[str, str, int]:
            last = next((g for g in reversed(self.games()) if g.margin is not None and name in (g.home, g.away)), None)
            if last is None:
                return qb, qb_name, 7
            at_home = last.home == name
            return (qb or (last.home_qb if at_home else last.away_qb),
                    qb_name if qb else (last.home_qb_name if at_home else last.away_qb_name),
                    min((day - last.date).days, MAX_REST))
        h = side(home, *((listed.home_qb, listed.home_qb_name) if listed else ("", "")))
        a = side(away, *((listed.away_qb, listed.away_qb_name) if listed else ("", "")))
        return Game(event.id, espn, day.year if day.month >= 7 else day.year - 1, day, home, away, None,
                    listed.neutral if listed else False, h[0], a[0], h[1], a[1],
                    listed.home_rest if listed else h[2], listed.away_rest if listed else a[2], None)

    # MarketAgent
    def stats(self, event: Event) -> Probs:
        return self.model.predict(self._game(event))

    def context(self, event: Event) -> str:
        g, r = self._game(event), self.model.ratings
        return (f"model expects {event.home} to win by {r.margin(g):+.1f} points, from past margins; quarterback ratings "
                f"in points: {g.home_qb_name or 'unknown'} {r.qb(g.home_qb):+.1f}, {g.away_qb_name or 'unknown'} "
                f"{r.qb(g.away_qb):+.1f}; days of rest {g.home_rest} and {g.away_rest}; {self.assumptions(event)}. "
                f"It knows nothing about other injuries or weather")

    def assumptions(self, event: Event) -> str:
        g = self._game(event)
        return (f"starting quarterbacks {g.away_qb_name or 'unknown'} ({event.away}) and "
                f"{g.home_qb_name or 'unknown'} ({event.home}); no other injuries or weather counted")

    def quotes(self, events: list[Event], paid: bool = True) -> tuple[dict[str, list[Quote]], list[str]]:
        sources = [lambda: kalshi.fetch("KXNFLGAME", by_name=True), lambda: polymarket.fetch("nfl")]
        if paid and self.has_paid:
            sources.append(lambda: odds_api.fetch(self.odds_key, "americanfootball_nfl", self.regions))
        listings, warnings = gather(sources)
        return attach(events, listings, team), warnings

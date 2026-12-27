"""NHL agent: official results and lineups, a team-and-player model, and moneyline prices."""
import json
import sqlite3
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple
from datetime import date, datetime, timedelta
from pathlib import Path

from ..feeds import kalshi, nhl, odds_api, polymarket
from ..feeds.common import Listing
from ..feeds.http import FeedError
from ..models import Event, Probs, Quote
from ..nhl_model import Lineups, NHLModel, train
from ..nhl_players import Goalie, Lineup, Skater
from ..nhl_types import Game
from ..store import LOCAL

TEAMS = {
    "ANA": "Anaheim Ducks", "BOS": "Boston Bruins", "BUF": "Buffalo Sabres", "CGY": "Calgary Flames",
    "CAR": "Carolina Hurricanes", "CHI": "Chicago Blackhawks", "COL": "Colorado Avalanche",
    "CBJ": "Columbus Blue Jackets", "DAL": "Dallas Stars", "DET": "Detroit Red Wings",
    "EDM": "Edmonton Oilers", "FLA": "Florida Panthers", "LAK": "Los Angeles Kings",
    "MIN": "Minnesota Wild", "MTL": "Montreal Canadiens", "NSH": "Nashville Predators",
    "NJD": "New Jersey Devils", "NYI": "New York Islanders", "NYR": "New York Rangers",
    "OTT": "Ottawa Senators", "PHI": "Philadelphia Flyers", "PIT": "Pittsburgh Penguins",
    "SJS": "San Jose Sharks", "SEA": "Seattle Kraken", "STL": "St. Louis Blues",
    "TBL": "Tampa Bay Lightning", "TOR": "Toronto Maple Leafs", "UTA": "Utah Mammoth",
    "VAN": "Vancouver Canucks", "VGK": "Vegas Golden Knights", "WSH": "Washington Capitals",
    "WPG": "Winnipeg Jets",
}
SHORT = {"NJ": "NJD", "LA": "LAK", "SJ": "SJS", "TB": "TBL"}
RELOCATED = {"ARI": "UTA"}  # carry the club's history to its new city
VOID_AFTER = timedelta(hours=48)
WORKERS = 4

GAMES = """CREATE TABLE IF NOT EXISTS nhl_games(
  id INTEGER PRIMARY KEY, season INTEGER, date TEXT, home TEXT, away TEXT,
  home_goals INTEGER, away_goals INTEGER, home_shots REAL, away_shots REAL)"""
LINEUPS = "CREATE TABLE IF NOT EXISTS nhl_lineups(game_id INTEGER PRIMARY KEY, data TEXT)"
LINEUP_BATCH = 200


def _plain(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return ascii_name.replace(".", "").lower().strip()


_CODES = {_plain(n): c for c, n in TEAMS.items()}


def team_code(name: str) -> str | None:
    """NHL abbreviation for any source's spelling of a team."""
    return name if name in TEAMS else SHORT.get(name) or _CODES.get(_plain(name))


def _local_day(event: Event) -> date:
    return event.start.astimezone(LOCAL).date()


class NHLAgent:
    key = "nhl"

    def __init__(self, db_path: str | Path, odds_key: str | None = None,
                 regions: list[str] | None = None):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=300)
        self.db.execute(GAMES)
        self.db.execute(LINEUPS)
        self._model: NHLModel | None = None
        self.sources: dict[str, Callable[[], list[Listing]]] = {
            "kalshi": lambda: kalshi.fetch("KXNHLGAME"),
            "polymarket": lambda: polymarket.fetch("nhl"),
        }
        if odds_key:
            self.sources["the odds api"] = lambda: odds_api.fetch(
                odds_key, "icehockey_nhl", regions or ["ca"])

    # past games
    def backfill(self, first: date, last: date) -> int:
        """Store every finished game from `first` to `last`, a month at a time.

        Safe to repeat. An interrupted run keeps the months already stored.
        """
        months: dict[tuple[int, int], list[date]] = {}
        for i in range((last - first).days + 1):
            d = first + timedelta(days=i)
            if d.month not in (7, 8, 9):
                months.setdefault((d.year, d.month), []).append(d)
        stored = 0
        self._model = None
        with ThreadPoolExecutor(WORKERS) as pool:
            for days in months.values():
                games = [g for data in pool.map(nhl.fetch_score, days) for g in nhl.parse_results(data)]
                with self.db:
                    self.db.executemany(
                        "INSERT OR REPLACE INTO nhl_games VALUES(?,?,?,?,?,?,?,?,?)",
                        [(g.id, g.season, g.date.isoformat(), RELOCATED.get(g.home, g.home),
                          RELOCATED.get(g.away, g.away), g.home_goals, g.away_goals,
                          g.home_shots, g.away_shots) for g in games])
                stored += len(games)
        return stored

    def backfill_lineups(self) -> int:
        """Store who played in every stored game that lacks it. Safe to stop and repeat."""
        ids = [r[0] for r in self.db.execute(
            "SELECT id FROM nhl_games WHERE id NOT IN (SELECT game_id FROM nhl_lineups) ORDER BY id")]
        stored = 0
        self._model = None
        with ThreadPoolExecutor(WORKERS) as pool:
            for i in range(0, len(ids), LINEUP_BATCH):
                batch = ids[i:i + LINEUP_BATCH]
                parsed = [(gid, nhl.parse_lineups(d))
                          for gid, d in zip(batch, pool.map(nhl.fetch_boxscore, batch))]
                rows = [(gid, json.dumps([astuple(side) for side in lines])) for gid, lines in parsed if lines]
                with self.db:
                    self.db.executemany("INSERT INTO nhl_lineups VALUES(?,?)", rows)
                stored += len(rows)
        return stored

    def lineups(self) -> Lineups:
        def side(data: list) -> Lineup:
            return Lineup(tuple(Goalie(*g) for g in data[0]), tuple(Skater(*s) for s in data[1]))
        return {gid: tuple(side(x) for x in json.loads(data))
                for gid, data in self.db.execute("SELECT game_id, data FROM nhl_lineups")}

    def refresh(self, today: date) -> None:
        """Add games finished since the last stored one."""
        last = self.db.execute("SELECT MAX(date) FROM nhl_games").fetchone()[0]
        if last:
            self.backfill(date.fromisoformat(last), today)
            self.backfill_lineups()

    def games(self) -> list[Game]:
        return [Game(r[0], r[1], date.fromisoformat(r[2]), *r[3:])
                for r in self.db.execute("SELECT * FROM nhl_games")]

    @property
    def model(self) -> NHLModel:
        if self._model is None:
            self._model = train(self.games(), self.lineups())
        return self._model

    # MarketAgent
    def upcoming(self, now: datetime, until: datetime) -> list[Event]:
        games = {}
        day = now.astimezone(LOCAL).date() - timedelta(days=1)
        while day <= until.astimezone(LOCAL).date():  # each reply covers a week
            games |= {g.id: g for g in nhl.parse_schedule(nhl.fetch_schedule(day))}
            day += timedelta(days=7)
        return sorted((Event(f"nhl:{g.id}", self.key, g.start, TEAMS[g.home], TEAMS[g.away])
                       for g in games.values() if now < g.start <= until
                       and g.home in TEAMS and g.away in TEAMS), key=lambda e: (e.start, e.id))

    def quotes(self, events: list[Event]) -> tuple[dict[str, list[Quote]], list[str]]:
        warnings: list[str] = []
        prices: dict[tuple, list[tuple[str, dict[str, float]]]] = {}
        for source in self.sources.values():
            try:
                listings = source()
            except FeedError as e:
                warnings.append(str(e))
                continue
            for item in listings:
                odds = {team_code(n): o for n, o in item.odds.items()}
                prices.setdefault((item.day, frozenset(odds)), []).append((item.book, odds))
        out = {}
        for e in events:
            home, away = team_code(e.home), team_code(e.away)
            out[e.id] = [Quote(book, side, odds[team])
                         for book, odds in prices.get((_local_day(e), frozenset((home, away))), [])
                         for side, team in (("home", home), ("away", away))]
        return out, warnings

    def _model_args(self, e: Event) -> tuple[str, str, date, int]:
        year = int(e.id.split(":")[1][:4])
        return team_code(e.home), team_code(e.away), _local_day(e), year * 10000 + year + 1

    def stats(self, event: Event) -> Probs:
        return self.model.predict(*self._model_args(event))

    def context(self, event: Event) -> str:
        f = self.model.state.features(*self._model_args(event))
        return (f"home minus away over the last 20 games: goal difference per game {f['goals']:+.2f}, "
                f"shot difference per game {f['shots']:+.1f}; rating gap {f['elo']:+.0f} Elo; "
                f"second night of a back-to-back: home {'yes' if f['home_b2b'] else 'no'}, "
                f"away {'yes' if f['away_b2b'] else 'no'}; "
                f"goalie edge {f['goalie']:+.2f} and skater edge {f['skaters']:+.2f} goals per game; "
                f"{self.assumptions(event)} (guessed from recent starts, not confirmed)")

    def assumptions(self, event: Event) -> str:
        players, day = self.model.state.players, _local_day(event)
        names = []
        for team in (event.away, event.home):
            line = players.expected(team_code(team), day)
            name = line.goalies[0].name if line and line.goalies else "unknown"
            names.append(f"{name} ({team})")
        return "expected starters: " + ", ".join(names)

    def result(self, event: Event, now: datetime) -> str | None:
        gid = int(event.id.split(":")[1])
        data = nhl.fetch_score(_local_day(event))
        for g in nhl.parse_results(data):
            if g.id == gid:
                return "home" if g.home_won else "away"
        listed = next((g for g in data["games"] if g["id"] == gid), None)
        if (listed and listed["gameScheduleState"] in ("PPD", "CNCL")) or now - event.start > VOID_AFTER:
            return "void"
        return None

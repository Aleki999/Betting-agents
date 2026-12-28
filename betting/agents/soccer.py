"""Soccer agent: the five big European leagues, with the draw as a third outcome."""
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from ..feeds import football_data, kalshi, odds_api, polymarket
from ..feeds.common import attach, gather
from ..models import Event, Probs, Quote
from ..names import club
from ..soccer_model import Match, SoccerModel, train
from .espn_agent import EspnAgent


@dataclass(frozen=True)
class League:
    espn: str
    history: str
    kalshi: str
    polymarket: str
    odds_api: str


LEAGUES = {
    "epl": League("soccer/eng.1", "E0", "KXEPLGAME", "epl", "soccer_epl"),
    "laliga": League("soccer/esp.1", "SP1", "KXLALIGAGAME", "la-liga", "soccer_spain_la_liga"),
    "bundesliga": League("soccer/ger.1", "D1", "KXBUNDESLIGAGAME", "bundesliga", "soccer_germany_bundesliga"),
    "seriea": League("soccer/ita.1", "I1", "KXSERIEAGAME", "sea", "soccer_italy_serie_a"),
    "ligue1": League("soccer/fra.1", "F1", "KXLIGUE1GAME", "ligue-1", "soccer_france_ligue_one"),
}
TABLE = """CREATE TABLE IF NOT EXISTS soccer_games(
  league TEXT, season INTEGER, date TEXT, home TEXT, away TEXT, home_goals INTEGER, away_goals INTEGER,
  home_shots INTEGER, away_shots INTEGER, close_home REAL, close_draw REAL, close_away REAL,
  PRIMARY KEY(league, season, home, away))"""


def season_of(day: date) -> int:
    return day.year if day.month >= 7 else day.year - 1


class SoccerAgent(EspnAgent):
    key = "soccer"
    predicts = True
    draws = True
    hours = 24.0  # European matches can start before the daily run

    def __init__(self, db_path: str | Path, odds_key: str | None = None, regions: list[str] | None = None,
                 leagues: list[str] | None = None, paid: set[str] | None = None):
        chosen = list(LEAGUES) if leagues is None else leagues
        unknown = set(chosen) - set(LEAGUES)
        if unknown:
            raise ValueError(f"unknown soccer leagues {sorted(unknown)}; choose from {', '.join(LEAGUES)}")
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=300)
        self.db.execute(TABLE)
        self.leagues = {k: LEAGUES[k].espn for k in chosen}
        self.odds_key, self.regions = odds_key, regions or ["ca"]
        self.paid = set(chosen) if paid is None else paid & set(chosen)
        self.has_paid = bool(odds_key and self.paid)
        self._model: SoccerModel | None = None

    @property
    def all_leagues(self) -> dict[str, str]:
        return {k: v.espn for k, v in LEAGUES.items()}

    # past matches
    def backfill(self, first_season: int, today: date) -> int:
        """Store results from `first_season` on. Safe to repeat."""
        stored = 0
        self._model = None
        for key in self.leagues:
            for season in range(first_season, season_of(today) + 1):
                ms = football_data.parse(football_data.fetch(LEAGUES[key].history, season), key, season)
                with self.db:
                    self.db.executemany(
                        "INSERT OR REPLACE INTO soccer_games VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(m.league, m.season, m.date.isoformat(), m.home, m.away, m.home_goals, m.away_goals,
                          m.home_shots, m.away_shots, *(m.close or (None, None, None))) for m in ms])
                stored += len(ms)
        return stored

    def refresh(self, today: date) -> None:
        self.backfill(season_of(today), today)

    def matches(self) -> list[Match]:
        return [Match(r[0], r[1], date.fromisoformat(r[2]), *r[3:9], None if r[9] is None else tuple(r[9:12]))
                for r in self.db.execute("SELECT * FROM soccer_games ORDER BY date, league, home")]

    def ready(self) -> bool:
        stored = dict(self.db.execute("SELECT league, COUNT(*) FROM soccer_games GROUP BY league"))
        return all(stored.get(k, 0) >= 300 for k in self.leagues)

    @property
    def model(self) -> SoccerModel:
        if self._model is None:
            ms = self.matches()
            self._model = train(ms, ms[-1].date + timedelta(days=1))
        return self._model

    # MarketAgent
    def quotes(self, events: list[Event], paid: bool = True) -> tuple[dict[str, list[Quote]], list[str]]:
        sources = []
        for key in sorted({self.league(e) for e in events}):
            x = LEAGUES[key]
            sources += [lambda x=x: kalshi.fetch(x.kalshi, outcomes=3, by_name=True),
                        lambda x=x: polymarket.fetch(x.polymarket)]
            if paid and self.odds_key and key in self.paid:
                sources.append(lambda x=x: odds_api.fetch(self.odds_key, x.odds_api, self.regions))
        listings, warnings = gather(sources)
        return attach(events, listings, club), warnings

    def stats(self, event: Event) -> Probs:
        return self.model.predict(self.league(event), club(event.home), club(event.away))

    def context(self, event: Event) -> str:
        r = self.model.ratings[self.league(event)]
        h, a = r.goals(club(event.home), club(event.away))
        return (f"model expects {h:.2f} goals for {event.home} and {a:.2f} for {event.away}, from results and "
                f"shots on target weighted towards the last year; it knows nothing about line-ups, injuries, "
                f"rotation or other competitions")

    def assumptions(self, event: Event) -> str:
        new = [t for t in (event.home, event.away) if not self.model.known(self.league(event), club(t))]
        text = "usual line-ups, no injuries or rotation"
        return text + (f"; no past matches found for {', '.join(new)}, rated as a newly promoted club" if new else "")

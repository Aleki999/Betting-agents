"""Esports agents: League of Legends and Counter-Strike 2, from Polymarket's match list."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ..esports_model import MIN_FIT, EsportsModel, Match, merge_ids, train
from ..feeds import esports, kalshi
from ..feeds.common import attach, gather
from ..feeds.polymarket import both_sides
from ..models import Event, Probs, Quote
from ..names import squad

KALSHI = {"lol": "KXLOLGAME", "cs2": "KXCS2GAME"}
VOID_AFTER = timedelta(days=7)  # cancelled matches can stay open for days
WORKERS = 6
RECHECK = timedelta(days=3)     # results can be confirmed late
TABLE = """CREATE TABLE IF NOT EXISTS esports_matches(
  game TEXT, id TEXT PRIMARY KEY, start TEXT, home TEXT, away TEXT, home_name TEXT, away_name TEXT,
  best_of INTEGER, home_maps INTEGER, away_maps INTEGER, tier INTEGER, league TEXT, token TEXT, close REAL)"""


class EsportsAgent:
    predicts = True
    has_paid = False  # The Odds API lists no esports
    hours = 24.0

    def __init__(self, game: str, db_path: str | Path):
        self.key = game
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=300)
        self.db.execute(TABLE)
        self._model: EsportsModel | None = None
        self._open: dict[str, dict] = {}

    # past matches
    def store(self, matches: list[Match]) -> None:
        self._model = None
        with self.db:
            self.db.executemany(
                "INSERT INTO esports_matches VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                [(m.game, m.id, m.start.astimezone(timezone.utc).isoformat(), m.home, m.away, m.home_name,
                  m.away_name, m.best_of, m.home_maps, m.away_maps, m.tier, m.league, m.token, m.close)
                 for m in matches])

    def backfill(self, first: date, last: date) -> int:
        """Store every finished match from `first` to `last`. Safe to stop and repeat."""
        before = self._count()
        days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        with ThreadPoolExecutor(WORKERS) as pool:
            for i in range(0, len(days), 30):
                for events in pool.map(lambda d: esports.fetch_closed(self.key, d), days[i:i + 30]):
                    self.store(esports.parse_results(events, self.key))
        return self._count() - before

    def refresh(self, today: date) -> None:
        last = self.db.execute("SELECT MAX(start) FROM esports_matches WHERE game=?", (self.key,)).fetchone()[0]
        if last:
            self.backfill(datetime.fromisoformat(last).date() - RECHECK, today + timedelta(days=1))

    def backfill_prices(self) -> int:
        """Add the pre-match market price to stored matches that lack it. For backtests."""
        todo = [(i, t, datetime.fromisoformat(s)) for i, t, s in self.db.execute(
            "SELECT id, token, start FROM esports_matches WHERE game=? AND close IS NULL AND token IS NOT NULL "
            "ORDER BY start DESC", (self.key,))]
        found = 0
        with ThreadPoolExecutor(WORKERS) as pool:
            for i in range(0, len(todo), 100):
                batch = todo[i:i + 100]
                prices = pool.map(lambda x: esports.fetch_price(x[1], x[2]), batch)
                rows = [(p, x[0]) for x, p in zip(batch, prices) if p]
                with self.db:
                    self.db.executemany("UPDATE esports_matches SET close=? WHERE id=?", rows)
                found += len(rows)
        return found

    def _count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM esports_matches WHERE game=?", (self.key,)).fetchone()[0]

    def _known_ids(self) -> dict[str, str]:
        """Plain team name -> permanent id, from matches that have one."""
        return {squad(name): team for col in ("home", "away") for team, name in self.db.execute(
            f"SELECT {col}, {col}_name FROM esports_matches WHERE game=? ORDER BY start", (self.key,))
            if team.isdigit() and team != squad(name)}

    def matches(self) -> list[Match]:
        rows = self.db.execute("SELECT * FROM esports_matches WHERE game=? ORDER BY start, id", (self.key,))
        return merge_ids([Match(r[0], r[1], datetime.fromisoformat(r[2]), *r[3:]) for r in rows], self._known_ids())

    def ready(self) -> bool:
        return self._count() >= MIN_FIT

    @property
    def model(self) -> EsportsModel:
        if self._model is None:
            self._model = train(self.matches())
        return self._model

    # MarketAgent
    def upcoming(self, now: datetime, until: datetime) -> list[Event]:
        out = []
        for e in esports.fetch_open(self.key, now, until):
            sides = esports.teams(e)
            if not sides or not e.get("startTime"):
                continue
            start = datetime.fromisoformat(e["startTime"])
            if now < start <= until:
                self._open[e["id"]] = e
                out.append(Event(f"{self.key}:{e['id']}", self.key, start, sides[0][1], sides[1][1]))
        return sorted(out, key=lambda e: (e.start, e.id))

    def _raw(self, event: Event) -> dict:
        eid = event.id.split(":")[1]
        if eid not in self._open:
            self._open[eid] = esports.fetch_event(eid)
        return self._open[eid]

    def quotes(self, events: list[Event], paid: bool = True) -> tuple[dict[str, list[Quote]], list[str]]:
        listings, warnings = gather([lambda: kalshi.fetch(KALSHI[self.key], by_name=True)])
        out = attach(events, listings, squad, strict=True)
        for e in events:
            odds = both_sides(esports.winner_market(self._raw(e)))
            if odds:
                out[e.id] += [Quote("polymarket", "home", odds[0]), Quote("polymarket", "away", odds[1])]
        return out, warnings

    def _teams(self, event: Event) -> list[str]:
        known = self._known_ids()
        return [known.get(i, i) for i, _ in esports.teams(self._raw(event))]

    def stats(self, event: Event) -> Probs:
        best, tier, _ = esports.info(self._raw(event))
        return self.model.predict(*self._teams(event), tier, best)

    def context(self, event: Event) -> str:
        best, tier, league = esports.info(self._raw(event))
        r = self.model.ratings
        home, away = self._teams(event)
        return (f"{league or 'unknown tournament'} (tier {tier or 'unknown'} of 5, 1 is the top), best of {best}; "
                f"rating {r.get(home, tier):.0f} against {r.get(away, tier):.0f} "
                f"({self.assumptions(event)})")

    def assumptions(self, event: Event) -> str:
        _, tier, league = esports.info(self._raw(event))
        counts = []
        for name, team in zip((event.home, event.away), self._teams(event)):
            n = self.model.ratings.played.get(team, 0)
            counts.append(f"{name} rated on {n} past match{'' if n == 1 else 'es'}")
        return f"{league or 'unknown tournament'}, tier {tier or '?'} of 5; unchanged rosters; " + ", ".join(counts)

    def result(self, event: Event, now: datetime) -> str | None:
        decided = esports.outcome(esports.fetch_event(event.id.split(":")[1]))
        return decided or ("void" if now - event.start > VOID_AFTER else None)

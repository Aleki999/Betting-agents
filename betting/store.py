"""SQLite ledger. Predictions can be added but never changed or removed."""
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .models import Bet, Event, Probs, Quote

START_BANKROLL = 1000.0
CLOSING_WINDOW = timedelta(minutes=90)
LOCAL = ZoneInfo("America/Toronto")

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, agent TEXT NOT NULL, start TEXT NOT NULL,
  home TEXT NOT NULL, away TEXT NOT NULL, result TEXT);
CREATE TABLE IF NOT EXISTS quotes(
  event_id TEXT NOT NULL REFERENCES events(id), book TEXT NOT NULL,
  outcome TEXT NOT NULL, odds REAL NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY(event_id, book, outcome, ts));
CREATE TABLE IF NOT EXISTS predictions(
  event_id TEXT NOT NULL REFERENCES events(id), variant TEXT NOT NULL,
  outcome TEXT NOT NULL, p REAL NOT NULL, ts TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(event_id, variant, outcome));
CREATE TABLE IF NOT EXISTS bets(
  event_id TEXT NOT NULL REFERENCES events(id), variant TEXT NOT NULL,
  outcome TEXT NOT NULL, book TEXT NOT NULL, odds REAL NOT NULL, stake REAL NOT NULL,
  p REAL NOT NULL, ts TEXT NOT NULL, profit REAL, PRIMARY KEY(event_id, variant));
CREATE TRIGGER IF NOT EXISTS predictions_no_update BEFORE UPDATE ON predictions
  BEGIN SELECT RAISE(ABORT, 'predictions are locked'); END;
CREATE TRIGGER IF NOT EXISTS predictions_no_delete BEFORE DELETE ON predictions
  BEGIN SELECT RAISE(ABORT, 'predictions are locked'); END;
"""


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _event(row: sqlite3.Row) -> Event:
    return Event(row["id"], row["agent"], datetime.fromisoformat(row["start"]),
                 row["home"], row["away"])


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=300)  # jobs can overlap
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    # events
    def add_event(self, e: Event) -> None:
        """Insert, or update the start time if it moved within the same day."""
        with self.db:
            self.db.execute(
                "INSERT INTO events(id,agent,start,home,away) VALUES(?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET start=excluded.start "
                "WHERE ABS(julianday(excluded.start)-julianday(events.start)) < 0.5",
                (e.id, e.agent, _iso(e.start), e.home, e.away))

    def settle(self, event_id: str, result: str) -> None:
        """Record the winner, or 'void' to return stakes. First result stands."""
        with self.db:
            cur = self.db.execute(
                "UPDATE events SET result=? WHERE id=? AND result IS NULL", (result, event_id))
            if cur.rowcount:
                self.db.execute(
                    "UPDATE bets SET profit = CASE WHEN ?='void' THEN 0 "
                    "WHEN outcome=? THEN stake*(odds-1) ELSE -stake END WHERE event_id=?",
                    (result, result, event_id))

    def unsettled(self, agent: str, now: datetime) -> list[Event]:
        """Started events we hold a prediction or prices for, but no result yet."""
        return [_event(r) for r in self.db.execute(
            "SELECT * FROM events WHERE agent=? AND result IS NULL AND start<=? "
            "AND (id IN (SELECT event_id FROM predictions) OR id IN (SELECT event_id FROM quotes)) "
            "ORDER BY start", (agent, _iso(now)))]

    def events_between(self, agent: str, start: datetime, end: datetime) -> list[Event]:
        """Predicted events starting in the window."""
        return [_event(r) for r in self.db.execute(
            "SELECT * FROM events WHERE agent=? AND start>=? AND start<=? "
            "AND id IN (SELECT event_id FROM predictions) ORDER BY start, id",
            (agent, _iso(start), _iso(end)))]

    # quotes
    def quotes_at(self, event_id: str, ts: str) -> list[Quote]:
        """The exact prices a prediction was made from."""
        return [Quote(r["book"], r["outcome"], r["odds"]) for r in self.db.execute(
            "SELECT * FROM quotes WHERE event_id=? AND ts=?", (event_id, ts))]

    def add_quotes(self, event_id: str, quotes: list[Quote], now: datetime) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO quotes VALUES(?,?,?,?,?)",
                [(event_id, q.book, q.outcome, q.odds, _iso(now)) for q in quotes])

    def closing_quotes(self, event_id: str) -> list[Quote]:
        """Each source's last prices after the pick and near the start."""
        ev = self.db.execute("SELECT start FROM events WHERE id=?", (event_id,)).fetchone()
        picked = self.db.execute("SELECT MIN(ts) FROM predictions WHERE event_id=?",
                                 (event_id,)).fetchone()[0] or ""
        start = datetime.fromisoformat(ev["start"])
        return [Quote(r["book"], r["outcome"], r["odds"]) for r in self.db.execute(
            "SELECT * FROM quotes q WHERE event_id=?1 AND ts>?2 AND ts = "
            "(SELECT MAX(ts) FROM quotes WHERE event_id=?1 AND book=q.book AND ts>=?3 AND ts<=?4)",
            (event_id, picked, _iso(start - CLOSING_WINDOW), _iso(start)))]

    def pregame_snapshots(self, agent: str) -> list[tuple[str, datetime, str | None, list[tuple[datetime, list[Quote]]]]]:
        """Per event: id, start, result, and each (time, prices) taken before the start, oldest first."""
        out: dict[str, tuple[str, datetime, str | None, dict[str, list[Quote]]]] = {}
        for r in self.db.execute(
                "SELECT q.*, e.start, e.result FROM quotes q JOIN events e ON e.id=q.event_id "
                "WHERE e.agent=? AND q.ts<e.start ORDER BY e.start, e.id, q.ts", (agent,)):
            shots = out.setdefault(r["event_id"], (
                r["event_id"], datetime.fromisoformat(r["start"]), r["result"], {}))[3]
            shots.setdefault(r["ts"], []).append(Quote(r["book"], r["outcome"], r["odds"]))
        return [(i, start, result, [(datetime.fromisoformat(ts), q) for ts, q in shots.items()])
                for i, start, result, shots in out.values()]

    def has_quotes(self, event_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM quotes WHERE event_id=? LIMIT 1", (event_id,)).fetchone() is not None

    # predictions
    def add_prediction(self, event_id: str, variant: str, probs: Probs,
                       now: datetime, note: str = "") -> None:
        start = self.db.execute("SELECT start FROM events WHERE id=?", (event_id,)).fetchone()[0]
        if now >= datetime.fromisoformat(start):
            raise ValueError(f"{event_id} has already started")
        with self.db:
            self.db.executemany(
                "INSERT INTO predictions VALUES(?,?,?,?,?,?)",
                [(event_id, variant, o, p, _iso(now), note) for o, p in probs.items()])

    def has_prediction(self, event_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM predictions WHERE event_id=? LIMIT 1",
                               (event_id,)).fetchone() is not None

    def predictions(self, event_id: str) -> dict[str, tuple[Probs, str, str]]:
        """Probabilities, time and note per version."""
        out: dict[str, tuple[Probs, str, str]] = {}
        for r in self.db.execute("SELECT * FROM predictions WHERE event_id=? ORDER BY variant",
                                 (event_id,)):
            out.setdefault(r["variant"], ({}, r["ts"], r["note"]))[0][r["outcome"]] = r["p"]
        return out

    # bets
    def bet(self, event_id: str, variant: str) -> Bet | None:
        r = self.db.execute("SELECT * FROM bets WHERE event_id=? AND variant=?",
                            (event_id, variant)).fetchone()
        return r and Bet(r["event_id"], r["outcome"], r["book"], r["odds"], r["stake"], r["p"])

    def add_bet(self, bet: Bet, variant: str, now: datetime) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO bets(event_id,variant,outcome,book,odds,stake,p,ts) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (bet.event_id, variant, bet.outcome, bet.book, bet.odds, bet.stake, bet.p, _iso(now)))

    def bankroll(self, agent: str, variant: str) -> float:
        profit = self.db.execute(
            "SELECT COALESCE(SUM(profit),0) FROM bets JOIN events ON id=event_id "
            "WHERE agent=? AND variant=?", (agent, variant)).fetchone()[0]
        return START_BANKROLL + profit

    def staked_on(self, agent: str, variant: str, day: datetime) -> float:
        """Total staked on events starting on the same Toronto calendar day."""
        want = day.astimezone(LOCAL).date()
        rows = self.db.execute("SELECT start, stake FROM bets JOIN events ON id=event_id "
                               "WHERE agent=? AND variant=?", (agent, variant))
        return sum(r["stake"] for r in rows
                   if datetime.fromisoformat(r["start"]).astimezone(LOCAL).date() == want)

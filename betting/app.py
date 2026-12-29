"""The app: one page per agent, served to this computer only. It reads the ledger and changes nothing."""
import json
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .books import SHARP, book_table, value_now
from .models import Event
from .odds import min_odds
from .scoring import MIN_BETS, MIN_GAMES, interval, scoreboard
from .sheet import ORDER
from .store import Store
from .strategy import MIN_EV

PAGE = Path(__file__).with_name("app.html")
RESULTS = 30
# What testing on past games showed (see README).
AGENTS = {
    "nhl": ("NHL", "Winner", "On 2,077 past games the market predicted better than this model. Mixing them showed no measurable gain."),
    "soccer": ("Soccer", "Home, draw or away after 90 minutes", "On 13,203 past matches the market beat this model in all five leagues."),
    "nfl": ("NFL", "Winner", "On 2,987 past games the market predicted better than this model. Mixing them showed no measurable gain."),
    "lol": ("LoL", "League of Legends match winner", "On 1,888 past matches the market predicted much better than this model."),
    "cs2": ("CS2", "Counter-Strike 2 match winner", "On 7,271 past matches the market predicted better than this model."),
}


def _game(store: Store, e: Event, books: Collection[str]) -> dict:
    predictions = store.predictions(e.id)
    first = next(iter(predictions.values()))[0]
    shown = [o for o in ORDER if o in first]
    versions = []
    for v, (probs, _, note) in predictions.items():
        bet = store.bet(e.id, v)
        versions.append({
            "version": v, "note": note, "probs": [probs[o] for o in shown],
            "min_odds": [min_odds(probs[o], MIN_EV) for o in shown],
            "bet": bet and {"side": e.side(bet.outcome), "odds": bet.odds, "book": bet.book, "stake": bet.stake,
                           "yours": bet.book in books}})
    return {"id": e.id, "title": e.title, "start": e.start.isoformat(),
            "sides": [{"name": e.side(o)} for o in shown], "versions": versions}


def _results(store: Store, agent: str) -> list[dict]:
    out = []
    for r in store.db.execute(
            "SELECT * FROM events WHERE agent=? AND result IS NOT NULL AND result!='void' "
            "AND id IN (SELECT event_id FROM predictions) ORDER BY start DESC LIMIT ?", (agent, RESULTS)):
        e = Event(r["id"], agent, datetime.fromisoformat(r["start"]), r["home"], r["away"])
        out.append({"title": e.title, "start": e.start.isoformat(), "winner": e.side(r["result"]),
                    "chance": {v: p[r["result"]] for v, (p, _, _) in store.predictions(e.id).items()},
                    "bets": {b["variant"]: round(b["profit"], 2) for b in store.db.execute(
                        "SELECT variant, profit FROM bets WHERE event_id=? AND profit IS NOT NULL", (e.id,))}})
    return out


def _value(store: Store, agent: str, books: Collection[str], now: datetime) -> list[dict]:
    """Generous prices when your books were last checked, for games not started yet."""
    out = []
    for r in store.db.execute("SELECT * FROM events WHERE agent=? AND start>? ORDER BY start",
                              (agent, now.astimezone(timezone.utc).isoformat(timespec="seconds"))).fetchall():
        marks = ",".join("?" * len(books))
        seen = store.db.execute(f"SELECT MAX(ts) FROM quotes WHERE event_id=? AND book IN ({marks})",
                                (r["id"], *books)).fetchone()[0]
        if not seen:
            continue
        e = Event(r["id"], agent, datetime.fromisoformat(r["start"]), r["home"], r["away"])
        out += [{"title": e.title, "start": e.start.isoformat(), "side": v.team, "odds": v.odds, "book": v.book,
                 "value": v.value, "seen": seen} for v in value_now([e], {e.id: store.quotes_at(e.id, seen)}, books)]
    return sorted(out, key=lambda v: -v["value"])


def agent_data(db: str | Path, key: str, books: list[str], now: datetime) -> dict:
    name, about, evidence = AGENTS[key]
    store = Store(db)
    try:
        return {
            "key": key, "name": name, "about": about, "evidence": evidence,
            "need_games": MIN_GAMES, "need_bets": MIN_BETS, "edge": MIN_EV, "sharp": sorted(SHARP),
            "upcoming": [_game(store, e, books) for e in store.events_between(key, now, now + timedelta(days=7))],
            "results": _results(store, key),
            "versions": {v: {"games": s.games, "log_loss": s.log_loss, "bets": s.bets, "profit": round(s.profit, 2),
                             "bankroll": round(store.bankroll(key, v), 2), "roi": s.roi, "clv": s.clv,
                             "clv_bets": s.clv_bets, "gain": s.gain_vs_a, "verdict": s.verdict}
                         for v, s in scoreboard(store, key).items()},
            "value": _value(store, key, books, now),
            "books": [{"book": b, "games": s.games, "cut": s.cut, "best": s.best_price_share, "value_bets": s.value_bets,
                       "clv": interval(s.clv), "returns": interval(s.returns)}
                      for b, s in sorted(book_table(store, key, books).items(), key=lambda t: t[1].cut)],
        }
    finally:
        store.db.close()


def make_server(db: str | Path, books: list[str], port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("localhost", "127.0.0.1"):  # another website posing as this address
                return self.send_error(403)
            path = self.path.split("?")[0]
            if path == "/":
                return self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
            key = path.removeprefix("/api/")
            if path.startswith("/api/") and key in AGENTS:
                data = agent_data(db, key, books, datetime.now(timezone.utc))
                return self._send(json.dumps(data).encode(), "application/json")
            self.send_error(404)

        def _send(self, body: bytes, kind: str):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(db: str | Path, books: list[str], port: int) -> None:
    try:
        server = make_server(db, books, port)
    except OSError as e:
        raise SystemExit(f"Cannot open the app on port {port} ({e.strerror}). It may already be running: "
                         f"http://localhost:{port}")
    print(f"Open http://localhost:{port} (Ctrl+C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

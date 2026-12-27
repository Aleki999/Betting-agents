"""Pre-game Kalshi prices of finished games, for backtesting against a real market."""
import csv
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import permutations
from pathlib import Path

from .common import MAX_SPREAD
from .http import get_json

BASE = "https://api.elections.kalshi.com/trade-api/v2"
GAME_LENGTH = timedelta(hours=3)  # Kalshi sets expected expiration this long after the start
FIELDS = ["date", "home", "away", "home_odds", "away_odds"]


@dataclass(frozen=True)
class PastGame:
    ticker: str  # the market on the home team
    day: date
    home: str
    away: str
    start: datetime


def past_games(markets: list[dict]) -> list[PastGame]:
    events: dict[str, dict[str, dict]] = {}
    for m in markets:  # KXNHLGAME-26DEC26UTALA-LA
        _, code, team = m["ticker"].split("-")
        events.setdefault(code, {})[team] = m
    out = []
    for code, sides in events.items():
        # The code is date, away, home. Needs both teams: LAFLA also ends in LA.
        for away, home in permutations(sides, 2):
            if code[7:] == away + home:
                m = sides[home]
                out.append(PastGame(m["ticker"], datetime.strptime(code[:7], "%y%b%d").date(), home, away,
                                    datetime.fromisoformat(m["expected_expiration_time"]) - GAME_LENGTH))
    return out


def closing_probability(candles: list[dict], start: datetime) -> float | None:
    """Midpoint of the last bid and ask at or before the start."""
    before = [c for c in candles if c["end_period_ts"] <= start.timestamp()]
    if not before:
        return None
    last = max(before, key=lambda c: c["end_period_ts"])

    def close(side: str) -> float:
        prices = last[side]
        return float(prices.get("close_dollars") or prices.get("close") or 0)
    bid, ask = close("yes_bid"), close("yes_ask")
    return (bid + ask) / 2 if 0 < bid < ask < 1 and ask - bid <= MAX_SPREAD else None


def fetch_markets(series: str) -> list[dict]:
    markets: list[dict] = []
    for path, extra in (("historical/markets", {}), ("markets", {"status": "settled"})):
        cursor = ""
        while True:
            page = get_json(f"{BASE}/{path}", {"series_ticker": series, "limit": 200,
                                               "cursor": cursor, **extra})
            markets += page["markets"]
            cursor = page.get("cursor")
            time.sleep(2)
            if not cursor or not page["markets"]:
                break
    return markets


def archive_cutoff() -> datetime:
    """Games settled before this moment are only in the archive."""
    return datetime.fromisoformat(get_json(f"{BASE}/historical/cutoff")["market_settled_ts"])


def _window(first: datetime, last: datetime) -> dict:
    return {"start_ts": int(first.timestamp()) - 3 * 3600, "end_ts": int(last.timestamp()),
            "period_interval": 60}


def fetch_recent(games: list[PastGame]) -> dict[str, list[dict]]:
    """Candles for one day's games in a single request."""
    reply = get_json(f"{BASE}/markets/candlesticks", {
        "market_tickers": ",".join(g.ticker for g in games),
        **_window(min(g.start for g in games), max(g.start for g in games))})
    return {m["market_ticker"]: m["candlesticks"] for m in reply["markets"]}


def fetch_archived(g: PastGame) -> list[dict]:
    return get_json(f"{BASE}/historical/markets/{g.ticker}/candlesticks",
                    _window(g.start, g.start))["candlesticks"]


def download(series: str, out: Path) -> int:
    """Append closing prices not in `out` yet. Safe to stop and run again."""
    done = set()
    if out.exists():
        with open(out, newline="", encoding="utf-8") as f:
            done = {(r["date"], r["home"], r["away"]) for r in csv.DictReader(f)}
    out.parent.mkdir(parents=True, exist_ok=True)
    games = [g for g in past_games(fetch_markets(series))
             if (g.day.isoformat(), g.home, g.away) not in done]
    cutoff = archive_cutoff()
    recent: dict[date, list[PastGame]] = {}
    for g in games:
        if g.start >= cutoff:
            recent.setdefault(g.day, []).append(g)
    added = 0
    with open(out, "a", newline="", encoding="utf-8", buffering=1) as f:
        w = csv.writer(f)
        if not f.tell():
            w.writerow(FIELDS)

        def save(g: PastGame, candles: list[dict]) -> int:
            p = closing_probability(candles, g.start)
            if p is None:
                return 0
            w.writerow([g.day, g.home, g.away, f"{1 / p:.4f}", f"{1 / (1 - p):.4f}"])
            return 1
        for day in recent.values():
            candles = fetch_recent(day)
            added += sum(save(g, candles.get(g.ticker, [])) for g in day)
        for g in games:
            if g.start < cutoff:
                added += save(g, fetch_archived(g))
                time.sleep(0.5)
    return added

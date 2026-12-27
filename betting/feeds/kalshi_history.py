"""Pre-game Kalshi prices of finished games, for backtesting against a real market."""
import csv
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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
    out = []
    for m in markets:
        _, code, team = m["ticker"].split("-")  # KXNHLGAME-26DEC26UTALA-LA, away then home
        teams = code[7:]
        if teams.endswith(team) and len(teams) > len(team):
            out.append(PastGame(m["ticker"], datetime.strptime(code[:7], "%y%b%d").date(), team,
                                teams[:-len(team)],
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


def _archived_before() -> datetime:
    return datetime.fromisoformat(get_json(f"{BASE}/historical/cutoff")["market_settled_ts"])


_cutoff: list[datetime] = []


def fetch_candles(g: PastGame) -> list[dict]:
    if not _cutoff:
        _cutoff.append(_archived_before())
    end = int(g.start.timestamp())
    params = {"start_ts": end - 3 * 3600, "end_ts": end, "period_interval": 60}
    if g.start < _cutoff[0]:
        return get_json(f"{BASE}/historical/markets/{g.ticker}/candlesticks", params)["candlesticks"]
    reply = get_json(f"{BASE}/markets/candlesticks", {"market_tickers": g.ticker, **params})
    return [c for m in reply["markets"] for c in m["candlesticks"]]


def download(series: str, out: Path, pause: float = 0.3) -> int:
    """Append closing prices not in `out` yet. Safe to stop and run again."""
    done = set()
    if out.exists():
        with open(out, newline="", encoding="utf-8") as f:
            done = {(r["date"], r["home"], r["away"]) for r in csv.DictReader(f)}
    out.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    with open(out, "a", newline="", encoding="utf-8", buffering=1) as f:
        w = csv.writer(f)
        if not f.tell():
            w.writerow(FIELDS)
        for g in past_games(fetch_markets(series)):
            if (g.day.isoformat(), g.home, g.away) in done:
                continue
            p = closing_probability(fetch_candles(g), g.start)
            if p is not None:
                w.writerow([g.day, g.home, g.away, f"{1 / p:.4f}", f"{1 / (1 - p):.4f}"])
                added += 1
            time.sleep(pause)
    return added

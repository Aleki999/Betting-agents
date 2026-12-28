"""Esports matches, results and past prices from Polymarket. Public data, no key needed."""
import json
import re
from datetime import date, datetime, timedelta

from ..esports_model import Match
from ..names import squad
from .http import get_json

URL = "https://gamma-api.polymarket.com/events"
PRICES = "https://data-api.polymarket.com/v2/prices-history"
TAGS = {"lol": "league-of-legends", "cs2": "counter-strike-2"}
PAGE = 100
PRICE_LEAD = timedelta(minutes=10)   # last price this long before the scheduled start
PRICE_AGE = timedelta(hours=6)


def winner_market(e: dict) -> dict | None:
    found = [m for m in e["markets"] if m.get("sportsMarketType") == "moneyline"]
    return found[0] if len(found) == 1 else None


def outcome(e: dict) -> str | None:
    """'home' or 'away' (first or second team), 'void', or None while undecided."""
    m = winner_market(e)
    if not e.get("closed") or not m:
        return None
    first, second = (float(p) for p in json.loads(m["outcomePrices"]))
    return "home" if first > 0.99 else "away" if second > 0.99 else "void"


def teams(e: dict) -> list[tuple[str, str]] | None:
    """(id, name) of the first and second team. The id is permanent where Polymarket has one."""
    m = winner_market(e)
    if not m:
        return None
    ids = {t["name"]: t.get("providerId") for t in e.get("teams") or []}
    names = json.loads(m["outcomes"])
    return [(str(ids.get(n) or squad(n)), n) for n in names] if len(names) == 2 else None


def info(e: dict) -> tuple[int, int | None, str]:
    """Best of, tournament tier (1 is the top) and tournament."""
    meta = e.get("eventMetadata") or {}
    best = re.search(r"\(BO(\d)\)", e["title"], re.I) or re.search(r"\|Bo(\d)", e.get("score") or "", re.I)
    tier = str(meta.get("leagueTier") or "")
    return int(best[1]) if best else 3, int(tier) if tier.isdigit() else None, meta.get("league") or ""


def scheduled(e: dict) -> datetime:
    """The earlier of the planned and the current start, so prices never include live play."""
    meta = e.get("eventMetadata") or {}
    return min(datetime.fromisoformat(t) for t in (e["startTime"], meta.get("originalStart")) if t)


def parse_results(events: list[dict], game: str) -> list[Match]:
    out = []
    for e in events:
        won, sides = outcome(e), teams(e)
        if won not in ("home", "away") or not sides or not e.get("startTime"):
            continue
        maps = re.search(r"\|(\d+)-(\d+)\|", e.get("score") or "")
        home, away = (int(maps[1]), int(maps[2])) if maps else (0, 0)
        if (home > away) != (won == "home") or home == away:  # no usable score: count the win only
            home, away = (1, 0) if won == "home" else (0, 1)
        best, tier, league = info(e)
        token = json.loads(winner_market(e).get("clobTokenIds") or '[""]')[0]
        out.append(Match(game, e["id"], scheduled(e), sides[0][0], sides[1][0], sides[0][1], sides[1][1],
                         best, home, away, tier, league, token or None, None))
    return out


def price_before(history: dict, start: datetime) -> float | None:
    """Each point is the price at the opening of its bucket (3 hours long for older matches),
    so one stamped before the start holds no live play. Resolution 0 marks the final result."""
    last = (start - PRICE_LEAD).timestamp()
    seen = [x for x in history["data"]
            if x["resolution_seconds"] and last - PRICE_AGE.total_seconds() <= x["timestamp"] <= last]
    price = max(seen, key=lambda x: x["timestamp"])["price"] if seen else None
    return price if price and 0 < price < 1 else None


def fetch_closed(game: str, day: date) -> list[dict]:
    """Closed events starting on one UTC day."""
    out: list[dict] = []
    while True:
        page = get_json(URL, {"tag_slug": TAGS[game], "closed": "true", "order": "startTime", "ascending": "true",
                              "limit": PAGE, "offset": len(out), "start_time_min": f"{day}T00:00:00Z",
                              "start_time_max": f"{day}T23:59:59Z"})
        out += page
        if len(page) < PAGE:
            return out


def fetch_open(game: str, now: datetime, until: datetime) -> list[dict]:
    return get_json(URL, {"tag_slug": TAGS[game], "closed": "false", "order": "startTime", "ascending": "true",
                          "limit": PAGE, "start_time_min": f"{now:%Y-%m-%dT%H:%M:%SZ}",
                          "start_time_max": f"{until:%Y-%m-%dT%H:%M:%SZ}"})


def fetch_event(event_id: str) -> dict:
    return get_json(f"{URL}/{event_id}")


def fetch_price(token: str, start: datetime) -> float | None:
    """Market chance of the first team just before the scheduled start."""
    return price_before(get_json(PRICES, {
        "tokenId": token, "start": int((start - PRICE_LEAD - PRICE_AGE).timestamp()),
        "end": int(start.timestamp())}), start)

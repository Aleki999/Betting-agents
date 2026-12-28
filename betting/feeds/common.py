from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from ..models import Event, Quote
from ..store import LOCAL
from .http import FeedError

MAX_SPREAD = 0.10  # wider exchange markets are too thin to trust
DRAW = "draw"


@dataclass(frozen=True)
class Listing:
    """One source's prices for one game, keyed by that source's team names (and DRAW)."""
    book: str
    day: date  # Toronto calendar day of the start
    odds: dict[str, float]


def exchange_odds(ask: float, fee_rate: float) -> float:
    """Decimal odds of buying at `ask`, after a fee of rate * p * (1 - p)."""
    return 1 / (ask + fee_rate * ask * (1 - ask))


def gather(sources: Iterable[Callable[[], list[Listing]]]) -> tuple[list[Listing], list[str]]:
    """All prices, plus a warning for each source that failed."""
    listings, warnings = [], []
    for source in sources:
        try:
            listings += source()
        except FeedError as e:
            warnings.append(str(e))
    return listings, warnings


def attach(events: list[Event], listings: list[Listing],
           canon: Callable[[str], str | None], strict: bool = False) -> dict[str, list[Quote]]:
    """Match prices to events by day and teams.

    A team plays once a day, so one recognised name is enough, unless the other
    name belongs to a different team we know. `strict` is for sports where teams
    can play twice a day: both names must match, and a repeated pairing is skipped.
    """
    pairs = Counter((e.start.astimezone(LOCAL).date(), frozenset((canon(e.home), canon(e.away))))
                    for e in events)
    known = {canon(t) for e in events for t in (e.home, e.away)}
    by_day: dict[date, list[tuple[str, dict[str, float]]]] = {}
    for x in listings:
        odds = {n if n == DRAW else canon(n) or n: o for n, o in x.odds.items()}
        by_day.setdefault(x.day, []).append((x.book, odds))
    out: dict[str, list[Quote]] = {}
    for e in events:
        home, away = canon(e.home), canon(e.away)
        out[e.id] = []
        for book, odds in by_day.get(e.start.astimezone(LOCAL).date(), []):
            teams = [t for t in odds if t != DRAW]
            if len(teams) != 2 or not {home, away} & set(teams):
                continue
            day = e.start.astimezone(LOCAL).date()
            if strict and ({home, away} != set(teams) or pairs[day, frozenset(teams)] > 1):
                continue
            h, a = teams if teams[0] == home or teams[1] == away else teams[::-1]
            if (h != home and h in known) or (a != away and a in known):
                continue
            out[e.id] += [Quote(book, "home", odds[h]), Quote(book, "away", odds[a])]
            if DRAW in odds:
                out[e.id].append(Quote(book, DRAW, odds[DRAW]))
    return out

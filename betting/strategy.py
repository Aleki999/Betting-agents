"""Decides which predictions become bets, and for how much."""
from collections.abc import Collection
from dataclasses import dataclass

from .models import Bet, Probs, Quote
from .odds import ev, kelly

MIN_EV = 0.03
KELLY_FRACTION = 0.25
MAX_BET = 0.01
MAX_DAY = 0.05


@dataclass
class Candidate:
    event_id: str
    probs: Probs
    quotes: list[Quote]


def usable_quotes(quotes: list[Quote], reference: Collection[str]) -> list[Quote]:
    """Books you can bet at; price-only sources are the fallback."""
    return [q for q in quotes if q.book not in reference] or list(quotes)


def best_quote(probs: Probs, quotes: list[Quote]) -> Quote | None:
    return max(quotes, key=lambda q: ev(probs[q.outcome], q.odds), default=None)


def decide(candidates: list[Candidate], bankroll: float, already_staked: float,
           reference: Collection[str] = ()) -> list[Bet]:
    """At most one bet per event, best edges first, within the daily limit."""
    options = []
    for c in candidates:
        q = best_quote(c.probs, usable_quotes(c.quotes, reference))
        if q and ev(c.probs[q.outcome], q.odds) >= MIN_EV:
            options.append((ev(c.probs[q.outcome], q.odds), c, q))
    options.sort(key=lambda o: -o[0])

    room = MAX_DAY * bankroll - already_staked
    bets = []
    for _, c, q in options:
        p = c.probs[q.outcome]
        stake = round(min(KELLY_FRACTION * kelly(p, q.odds), MAX_BET) * bankroll, 2)
        stake = min(stake, round(room, 2))
        if stake <= 0:
            break
        bets.append(Bet(c.event_id, q.outcome, q.book, q.odds, stake, p))
        room -= stake
    return bets

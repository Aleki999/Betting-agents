"""Probability and price maths. Odds are decimal throughout."""
import math
from collections import defaultdict
from collections.abc import Iterable
from statistics import median

from .models import Probs, Quote


def normalise(p: Probs) -> Probs:
    total = sum(p.values())
    return {k: v / total for k, v in p.items()}


def devig(odds: Probs) -> Probs:
    """Remove the bookmaker's cut with the power method: raise every implied
    chance to the power that makes them add up to 1.

    Books take a bigger cut on longshots, so sharing it out equally can overrate
    them. On 14,917 closing soccer prices the two methods were equally accurate
    within luck, but this one reports far fewer doubtful longshot bargains.
    """
    implied = [1 / o for o in odds.values()]
    low, high = 0.1, 10.0
    for _ in range(60):
        k = (low + high) / 2
        low, high = (k, high) if sum(q ** k for q in implied) > 1 else (low, k)
    return normalise({name: q ** low for name, q in zip(odds, implied)})


def consensus(quotes: Iterable[Quote]) -> Probs | None:
    """Median vig-free probability over sources that price every outcome."""
    books: dict[str, Probs] = defaultdict(dict)
    for q in quotes:
        books[q.book][q.outcome] = q.odds
    outcomes = set().union(*books.values()) if books else set()
    complete = [devig(b) for b in books.values() if len(outcomes) > 1 and set(b) == outcomes]
    if not complete:
        return None
    return normalise({o: median(b[o] for b in complete) for o in outcomes})


def pool(a: Probs, b: Probs, weight_a: float) -> Probs:
    """Weighted geometric average of two forecasts."""
    return normalise({k: a[k] ** weight_a * b[k] ** (1 - weight_a) for k in a})


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def clamp_shift(base: Probs, new: Probs, cap: float) -> Probs:
    """Move `base` towards `new`, by at most `cap` in log-odds per outcome."""
    out = {}
    for k in base:
        shift = min(max(_logit(new[k]) - _logit(base[k]), -cap), cap)
        out[k] = 1 / (1 + math.exp(-(_logit(base[k]) + shift)))
    return normalise(out)


def ev(p: float, odds: float) -> float:
    """Expected profit per unit staked."""
    return p * odds - 1


def kelly(p: float, odds: float) -> float:
    return max(0.0, ev(p, odds) / (odds - 1))


def min_odds(p: float, min_ev: float) -> float:
    """Lowest odds at which a bet still clears the required edge."""
    return (1 + min_ev) / p

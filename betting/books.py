"""Compares the sportsbooks you can use with the sharpest prices available.

No prediction is involved: a book is generous when it pays more than the fair
odds implied by sources that are hard to beat.
"""
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field

from .models import Event, Probs, Quote
from .odds import consensus, ev
from .store import CLOSING_WINDOW, Store
from .strategy import MIN_EV

SHARP = {"pinnacle", "kalshi", "polymarket", "betfair_ex_eu", "matchbook"}


@dataclass(frozen=True)
class Value:
    event: Event
    book: str
    team: str
    odds: float
    value: float  # expected profit per unit staked


@dataclass
class BookScore:
    games: int = 0
    value_bets: int = 0
    returns: list[float] = field(default_factory=list)  # settled value bets
    clv: list[float] = field(default_factory=list)      # value bets with a closing price
    _cuts: list[float] = field(default_factory=list)
    _best: list[bool] = field(default_factory=list)

    @property
    def cut(self) -> float:
        return sum(self._cuts) / len(self._cuts)

    @property
    def best_price_share(self) -> float:
        """How often no other book of yours pays more, over every outcome."""
        return sum(self._best) / len(self._best)


def _by_book(quotes: list[Quote]) -> dict[str, dict[str, float]]:
    books: dict[str, dict[str, float]] = defaultdict(dict)
    for q in quotes:
        books[q.book][q.outcome] = q.odds
    return books


def fair(quotes: list[Quote], excluding: str = "") -> Probs | None:
    return consensus(q for q in quotes if q.book in SHARP and q.book != excluding)


def value_now(events: list[Event], quotes: dict[str, list[Quote]], bettable: Collection[str]) -> list[Value]:
    found = []
    for e in events:
        for q in quotes[e.id]:
            p = fair(quotes[e.id], q.book) if q.book in bettable else None
            if p and q.outcome in p and ev(p[q.outcome], q.odds) >= MIN_EV:
                found.append(Value(e, q.book, e.side(q.outcome), q.odds,
                                   ev(p[q.outcome], q.odds)))
    return sorted(found, key=lambda v: -v.value)


def book_table(store: Store, agent: str, bettable: Collection[str]) -> dict[str, BookScore]:
    """Scores per book. Prices come from a game's first snapshot; at most one
    value bet per book and game, taken the first time it appears."""
    out: dict[str, BookScore] = defaultdict(BookScore)
    for _, start, result, snapshots in store.pregame_snapshots(agent):
        closed, close = snapshots[-1]
        priced, bet = set(), set()
        for ts, quotes in snapshots:
            books = {b: o for b, o in _by_book(quotes).items() if b in bettable}
            for book, odds in books.items():
                p = fair(quotes, book)
                if p is None or set(p) != set(odds):
                    continue
                s = out[book]
                if book not in priced:
                    priced.add(book)
                    s.games += 1
                    s._cuts.append(sum(1 / o for o in odds.values()) - 1)
                    s._best += [o >= max(b.get(side, 0) for b in books.values()) for side, o in odds.items()]
                side = max(odds, key=lambda k: ev(p[k], odds[k]))
                if book in bet or ev(p[side], odds[side]) < MIN_EV:
                    continue
                bet.add(book)
                s.value_bets += 1
                if result and result != "void":
                    s.returns.append(odds[side] - 1 if side == result else -1.0)
                # A later price near the start; never the snapshot the bet itself came from.
                end = fair(close, book) if closed > ts and closed >= start - CLOSING_WINDOW else None
                if end:
                    s.clv.append(odds[side] * end[side] - 1)
    return dict(out)

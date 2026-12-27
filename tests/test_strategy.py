import pytest
from betting.models import Quote
from betting.strategy import Candidate, decide


def cand(eid, p_home, *quotes):
    return Candidate(eid, {"home": p_home, "away": 1 - p_home}, list(quotes))


def test_bets_best_price_when_edge_is_big_enough():
    c = cand("e", 0.55, Quote("x", "home", 1.90), Quote("y", "home", 1.95), Quote("y", "away", 1.95))
    [bet] = decide([c], 1000, 0)
    assert (bet.outcome, bet.book, bet.odds) == ("home", "y", 1.95)
    # quarter Kelly = .25 * .0725/.95 = 1.9%, capped at 1%
    assert bet.stake == 10


def test_small_edge_uses_quarter_kelly_below_the_cap():
    [bet] = decide([cand("e", 0.518, Quote("x", "home", 2.0))], 1000, 0)
    assert bet.stake == pytest.approx(0.25 * 0.036 * 1000)


def test_passes_below_three_percent():
    assert decide([cand("e", 0.51, Quote("x", "home", 2.0))], 1000, 0) == []


def test_one_bet_per_event():
    c = cand("e", 0.5, Quote("x", "home", 2.2), Quote("x", "away", 2.3))
    [bet] = decide([c], 1000, 0)
    assert bet.outcome == "away"


def test_daily_cap_prefers_best_edges():
    cs = [cand(f"e{i}", 0.55 + i / 100, Quote("x", "home", 2.0)) for i in range(8)]
    bets = decide(cs, 1000, already_staked=20)
    assert [b.event_id for b in bets] == ["e7", "e6", "e5"]
    assert sum(b.stake for b in bets) == 30


def test_reference_book_used_only_when_nothing_else_quotes():
    ref, real = Quote("kalshi", "home", 2.3), Quote("betmgm", "home", 2.1)
    [b] = decide([cand("e", 0.55, ref, real)], 1000, 0, reference={"kalshi"})
    assert b.book == "betmgm"
    [b] = decide([cand("e", 0.55, ref)], 1000, 0, reference={"kalshi"})
    assert b.book == "kalshi"


def test_no_bets_when_bankroll_is_gone():
    assert decide([cand("e", 0.6, Quote("x", "home", 2.0))], 0, 0) == []

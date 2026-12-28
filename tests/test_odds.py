import pytest
from betting.models import Quote
from betting.odds import clamp_shift, consensus, devig, ev, kelly, min_odds, pool


def q(book, home, away):
    return [Quote(book, "home", home), Quote(book, "away", away)]


def test_devig_removes_bookmaker_cut():
    p = devig({"home": 1.91, "away": 1.91})
    assert p == pytest.approx({"home": 0.5, "away": 0.5})


def test_devig_handles_three_outcomes():
    p = devig({"home": 2.5, "draw": 3.3, "away": 2.9})
    assert sum(p.values()) == pytest.approx(1)
    assert p["home"] > p["away"] > p["draw"]


def test_consensus_is_not_dragged_by_one_outlier():
    quotes = q("a", 2.0, 2.0) + q("b", 2.0, 2.0) + q("c", 5.0, 1.2)
    assert consensus(quotes)["home"] == pytest.approx(0.5)


def test_consensus_ignores_sources_missing_an_outcome():
    assert consensus([]) is None
    assert consensus([Quote("b", "home", 2.0)]) is None
    assert consensus(q("a", 2.0, 2.0) + [Quote("b", "home", 9.0)])["home"] == pytest.approx(0.5)


def test_pool_weights_and_normalises():
    a, b = {"home": 0.6, "away": 0.4}, {"home": 0.4, "away": 0.6}
    assert pool(a, b, 1.0) == pytest.approx(a)
    assert pool(a, b, 0.5) == pytest.approx({"home": 0.5, "away": 0.5})


def test_clamp_shift_limits_how_far_research_moves_a_probability():
    base = {"home": 0.5, "away": 0.5}
    out = clamp_shift(base, {"home": 0.99, "away": 0.01}, 0.4)
    assert out["home"] == pytest.approx(0.5987, abs=1e-3)  # log-odds +0.4
    assert sum(out.values()) == pytest.approx(1)


def test_clamp_shift_keeps_small_changes_as_they_are():
    new = {"home": 0.53, "away": 0.47}
    assert clamp_shift({"home": 0.5, "away": 0.5}, new, 0.4) == pytest.approx(new)


def test_ev_kelly_and_min_odds():
    assert ev(0.5, 2.1) == pytest.approx(0.05)
    assert kelly(0.5, 2.1) == pytest.approx(0.05 / 1.1)
    assert kelly(0.4, 2.0) == 0
    assert ev(0.5, min_odds(0.5, 0.03)) == pytest.approx(0.03)


def test_devig_takes_more_of_the_cut_from_longshots():
    p = devig({"home": 1.25, "draw": 6.0, "away": 12.0})
    raw = {"home": 1 / 1.25, "draw": 1 / 6, "away": 1 / 12}
    assert sum(p.values()) == pytest.approx(1)
    assert p["away"] / raw["away"] < p["draw"] / raw["draw"] < p["home"] / raw["home"]


def test_devig_handles_prices_without_a_cut():
    p = devig({"home": 2.1, "away": 2.1})
    assert p == pytest.approx({"home": .5, "away": .5})

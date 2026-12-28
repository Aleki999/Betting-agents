import random
from dataclasses import replace
from datetime import date, timedelta
import numpy as np
import pytest
from betting.soccer_model import Match, backtest, fit, train


def season(n=5, seed=1, first=2018):
    """Double round robins where club 0 is strongest and club 9 weakest."""
    rng, out = np.random.default_rng(seed), []
    for s in range(n):
        pairs = [(h, a) for h in range(10) for a in range(10) if h != a]
        random.Random(s).shuffle(pairs)
        for i, (h, a) in enumerate(pairs):
            lh, la = 1.5 * np.exp((a - h) * .09), 1.15 * np.exp((h - a) * .09)
            hs, as_ = int(rng.poisson(lh * 3)), int(rng.poisson(la * 3))
            out.append(Match("epl", first + s, date(first + s, 8, 15) + timedelta(days=3 * i), f"t{h}", f"t{a}",
                             int(rng.poisson(lh)), int(rng.poisson(la)), hs, as_))
    return out


def test_probabilities_add_up_and_favour_the_better_team():
    ms = season()
    r = fit(ms, date(2024, 1, 1))
    p = r.probs("t0", "t9")
    assert sum(p.values()) == pytest.approx(1) and p["home"] > .6 > p["away"]
    assert r.probs("t5", "t5")["home"] > r.probs("t5", "t5")["away"]  # home advantage


def test_a_club_never_seen_is_rated_below_average():
    r = fit(season(), date(2024, 1, 1))
    assert r.probs("new", "t4")["home"] < r.probs("t4", "t4")["home"]


def test_fit_ignores_matches_on_or_after_the_day():
    ms = season()
    day = ms[-20].date
    a = fit(ms, day).probs("t0", "t9")
    changed = [replace(m, home_goals=9) if m.date >= day else m for m in ms]
    assert fit(changed, day).probs("t0", "t9") == a


def test_backtest_beats_base_rates_and_never_uses_the_future():
    ms = season()
    r = backtest(ms)
    assert r.games > 200 and r.stats_log_loss < r.base_log_loss
    last = max(m.date for m in ms)
    flipped = [replace(m, home_goals=m.away_goals, away_goals=m.home_goals) if m.date == last else m for m in ms]
    p, q = backtest(ms).predictions, backtest(flipped).predictions
    assert p == q


def test_backtest_compares_with_closing_odds():
    ms = [replace(m, close=(3.0, 3.0, 3.0)) for m in season()]
    r = backtest(ms)
    assert r.market_games == r.games
    assert r.gain_vs_market[0.7][0] > 0  # flat prices are beatable


def test_train_predicts_with_calibration():
    m = train(season(), date(2024, 1, 1))
    p = m.predict("epl", "t0", "t9")
    assert set(p) == {"home", "draw", "away"} and sum(p.values()) == pytest.approx(1)
    assert m.known("epl", "t0") and not m.known("epl", "zzz")

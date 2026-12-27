import math, random
from dataclasses import replace
from datetime import date, timedelta
import pytest
from betting.nhl_model import Tracker, backtest, train
from betting.nhl_types import Game

TEAMS = [f"T{i}" for i in range(12)]


def league(seasons=3, games=700, seed=3):
    """Synthetic league whose better teams really do win more."""
    rng = random.Random(seed)
    strength = {t: (i - 5.5) / 5.5 * 0.8 for i, t in enumerate(TEAMS)}
    out, gid = [], 0
    for s in range(seasons):
        day = date(2020 + s, 10, 1)
        for i in range(games):
            if i % 6 == 0:
                day += timedelta(days=1)
                today = rng.sample(TEAMS, 12)
            h, a = today[2 * (i % 6)], today[2 * (i % 6) + 1]
            p = 1 / (1 + math.exp(-(strength[h] - strength[a] + 0.2)))
            win = rng.random() < p
            gid += 1
            out.append(Game(gid, 2020 + s, day, h, a, 4 if win else 2, 2 if win else 4, 30, 30))
    return out


def test_features_do_not_see_the_game_itself_or_the_future():
    games = league(1, 200)
    def feats(gs):
        t, out = Tracker(), []
        for g in gs:
            out.append(t.features(g.home, g.away, g.date, g.season))
            t.update(g)
        return out
    flipped = games[:100] + [replace(g, home_goals=g.away_goals, away_goals=g.home_goals)
                             for g in games[100:]]
    assert feats(games)[:101] == feats(flipped)[:101]
    assert feats(games)[110:] != feats(flipped)[110:]


def test_back_to_back_is_flagged():
    t = Tracker()
    d = date(2025, 11, 1)
    t.update(Game(1, 2025, d, "A", "B", 3, 2, 30, 28))
    f = t.features("A", "C", d + timedelta(days=1), 2025)
    assert (f["home_b2b"], f["away_b2b"]) == (1, 0)
    assert t.features("A", "C", d + timedelta(days=2), 2025)["home_b2b"] == 0


def test_unknown_team_gets_neutral_features():
    f = Tracker().features("X", "Y", date(2025, 11, 1), 2025)
    assert all(v == 0 for v in f.values())


def test_model_finds_real_signal_out_of_sample():
    r = backtest(league())
    assert r.games == 1400  # first season is training only
    assert r.stats_log_loss < r.home_rate_log_loss - 0.02


def test_model_does_not_invent_signal_from_noise():
    rng = random.Random(9)
    games = [replace(g, home_goals=h, away_goals=5 - h) for g in league()
             for h in [rng.choice([2, 3])]]
    r = backtest(games)
    assert abs(r.stats_log_loss - r.home_rate_log_loss) < 0.02


def test_backtest_compares_with_market_where_odds_exist():
    games = league()
    g = games[-1]
    r = backtest(games, {(g.date.isoformat(), g.home, g.away): (1.9, 1.9)})
    assert r.market_games == 1
    assert r.market_log_loss == pytest.approx(math.log(2))
    assert set(r.pooled_log_loss) == {0.0, 0.25, 0.5, 0.7, 0.85, 1.0}
    assert r.pooled_log_loss[1.0] == pytest.approx(r.market_log_loss)


def test_trained_model_favours_stronger_team():
    m = train(league())
    d = date(2023, 5, 1)
    assert m.predict("T11", "T0", d, 2022)["home"] > 0.65
    assert m.predict("T0", "T11", d, 2022)["home"] < 0.45


def test_training_needs_enough_games():
    with pytest.raises(ValueError, match="backfill"):
        train(league(1, 50))

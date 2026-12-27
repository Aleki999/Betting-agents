import json, random
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
import pytest
from betting.feeds import nhl
from betting.nhl_model import Game, backtest, train
from betting.nhl_players import Goalie, Lineup, PlayerTracker, Skater

FIX = Path(__file__).parent / "fixtures"
D = date(2025, 11, 1)


def team(goalie, skaters, saves=27, shots=30, goals=0):
    return Lineup((Goalie(goalie, True, shots, saves),),
                  tuple(Skater(s, "F", goals, 0, 2) for s in skaters))


def game(i, day, home="A", away="B"):
    return Game(i, 2025, day, home, away, 3, 2, 30, 30)


def test_boxscore_gives_starter_and_dressed_skaters():
    home, away = nhl.parse_lineups(json.loads((FIX / "nhl_boxscore.json").read_text()))
    assert home.starter == 8476883 and len(home.skaters) == 18
    g = next(g for g in home.goalies if g.starter)
    assert (g.shots, g.saves) == (32, 31)
    assert {s.position for s in home.skaters} == {"F", "D"}


def test_boxscore_without_player_data_is_skipped():
    assert nhl.parse_lineups({"id": 1, "gameState": "FUT"}) is None


def test_better_goalie_raises_the_goalie_feature():
    t = PlayerTracker()
    for i in range(30):
        t.update(game(i, D + timedelta(days=2 * i)), team(1, [10], saves=29), team(2, [20], saves=25))
    f = t.features(team(1, [10]), team(2, [20]))
    assert f["goalie"] > 0
    assert t.features(team(2, [10]), team(1, [20]))["goalie"] == pytest.approx(-f["goalie"])


def test_one_hot_night_is_mostly_discounted():
    t = PlayerTracker()
    t.update(game(1, D), team(1, [10], saves=30), team(2, [20], saves=27))
    assert 0 < t.features(team(1, [10]), team(2, [20]))["goalie"] < 0.2  # goals per game


def test_missing_star_lowers_the_skater_feature():
    t = PlayerTracker()
    star = Skater(10, "F", 2, 1, 5)
    for i in range(20):
        t.update(game(i, D + timedelta(days=2 * i)), Lineup((), (star, Skater(11, "F", 0, 0, 1))), team(2, [20, 21]))
    full, without = Lineup((), (star, Skater(11, "F", 0, 0, 0))), team(1, [11, 12])
    assert t.features(full, team(2, [20, 21]))["skaters"] > t.features(without, team(2, [20, 21]))["skaters"]


def test_expected_starter_is_the_regular_but_rests_on_back_to_backs():
    t = PlayerTracker()
    for i in range(10):
        t.update(game(i, D + timedelta(days=2 * i)), team(1 if i % 4 else 3, [10]), team(2, [20]))
    last = D + timedelta(days=18)  # goalie 1 played this one
    assert t.expected("A", last + timedelta(days=2)).starter == 1
    assert t.expected("A", last + timedelta(days=1)).starter == 3
    assert {s.id for s in t.expected("A", last + timedelta(days=2)).skaters} == {10}


def test_unknown_team_has_no_expected_lineup_and_neutral_features():
    t = PlayerTracker()
    assert t.expected("Z", D) is None
    assert t.features(None, team(1, [10])) == {"goalie": 0.0, "skaters": 0.0}


def test_expected_mode_never_sees_the_real_lineup():
    """Changing who actually played a game must not change that game's own forecast."""
    rng = random.Random(4)
    games, lines = [], {}
    for i in range(1300):
        s = 2020 + i // 650
        h, a = rng.sample(["A", "B", "C", "D"], 2)
        g = Game(i, s, date(s, 10, 1) + timedelta(days=(i % 650) // 2), h, a, *rng.choice([(3, 2), (2, 3)]), 30, 30)
        games.append(g)
        lines[i] = tuple(team(ord(x) * 10 + rng.randrange(2), [ord(x) * 100 + k for k in range(4)],
                              saves=rng.randrange(24, 30)) for x in (h, a))
    swapped = dict(lines)
    swapped[1299] = (team(777, [1, 2]), team(888, [3, 4]))
    a = backtest(games, lineups=lines, mode="expected")
    b = backtest(games, lineups=swapped, mode="expected")
    assert a.stats_log_loss == b.stats_log_loss
    k1 = backtest(games, lineups=lines, mode="known")
    k2 = backtest(games, lineups=swapped, mode="known")
    assert k1.stats_log_loss != k2.stats_log_loss


def test_model_learns_that_goalies_matter():
    rng = random.Random(5)
    games, lines = [], {}
    for i in range(2000):
        s = 2020 + i // 1000
        good_home = rng.random() < 0.5
        good_away = rng.random() < 0.5
        p = 0.5 + 0.2 * (good_home - good_away)
        w = rng.random() < p
        h, a = rng.sample(["A", "B", "C", "D"], 2)
        g = Game(i, s, date(s, 10, 1) + timedelta(days=(i % 1000) // 4), h, a, 3 if w else 2, 2 if w else 3, 30, 30)
        games.append(g)
        lines[i] = (team(1 if good_home else 2, [10], saves=28 if good_home else 26),
                    team(3 if good_away else 4, [20], saves=28 if good_away else 26))
    plain, known = backtest(games), backtest(games, lineups=lines, mode="known")
    assert known.stats_log_loss < plain.stats_log_loss - 0.01


def test_backtest_reports_range_of_gain_over_market():
    from tests.test_nhl_model import league
    games = league()
    closing = {(g.date.isoformat(), g.home, g.away): (1.9, 1.9) for g in games}
    lo, mean, hi = backtest(games, closing).gain_vs_market[0.7]
    assert lo < mean < hi and lo > 0  # coin-flip prices are beatable here

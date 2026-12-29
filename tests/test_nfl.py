from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pytest
from betting.agents.nfl import NFLAgent
from betting.cli import main
from betting.feeds import nflverse
from betting.models import Event
from betting.nfl_model import Game, backtest, fit, train

TEXT = (Path(__file__).parent / "fixtures/nflverse_games.csv").read_text()


def seasons(first=2002, n=8, seed=3):
    """Eight teams, T0 strongest. T1 loses its star passer for the last season."""
    rng, out = np.random.default_rng(seed), []
    for s in range(first, first + n):
        for week in range(16):
            order = rng.permutation(8)
            for k in range(4):
                h, a = int(order[2 * k]), int(order[2 * k + 1])
                qb = lambda t: "backup" if t == 1 and s == first + n - 1 else f"q{t}"
                strength = lambda t: 10 - 3 * t - (12 if qb(t) == "backup" else 0)
                margin = int(round(strength(h) - strength(a) + 2 + rng.normal(0, 12))) or 1
                out.append(Game(f"{s}_{week}_{k}", str(len(out)), s, date(s, 9, 7) + timedelta(days=7 * week), f"T{h}", f"T{a}",
                                margin, False, qb(h), qb(a), qb(h), qb(a), 7, 7, None))
    return out


def test_file_rows_become_games():
    g = {x.id: x for x in nflverse.parse(TEXT)}
    old = g["2016_02_ATL_OAK"]
    assert old.home == "Raiders" and old.margin == -7 and old.close[0] > 1  # moved and renamed clubs keep their history
    nxt = g["2026_17_BAL_CIN"]
    assert nxt.margin is None and nxt.espn == "401873156" and nxt.home_qb_name == "Joe Burrow"
    assert nxt.close[0] == pytest.approx(1 + 100 / 434)
    assert any(x.neutral for x in g.values()) and not nxt.neutral


def test_better_team_and_home_field_win_more():
    m = train(seasons(), date(2010, 2, 1))
    even = Game("x", "", 2009, date(2010, 2, 1), "T0", "T7", None, False, "q0", "q7", "", "", 7, 7, None)
    p = m.predict(even)
    assert p["home"] > .7 and sum(p.values()) == pytest.approx(1)
    same = replace(even, away="T0", away_qb="q0")
    assert m.predict(same)["home"] > .5 and m.predict(replace(same, neutral=True))["home"] == pytest.approx(.5, abs=.03)


def test_an_unknown_quarterback_lowers_the_chance():
    m = train(seasons(), date(2010, 2, 1))
    g = Game("x", "", 2009, date(2010, 2, 1), "T3", "T4", None, False, "q3", "q4", "", "", 7, 7, None)
    assert m.predict(replace(g, home_qb="rookie"))["home"] < m.predict(g)["home"] - .05


def test_fit_and_backtest_never_use_the_future():
    gs = seasons()
    day = gs[-8].date
    flipped = [replace(g, margin=-g.margin) if g.date >= day else g for g in gs]
    assert fit(gs, day).coef.tolist() == fit(flipped, day).coef.tolist()
    last = [g for g in gs if g.date < gs[-1].date]
    flipped = last + [replace(g, margin=-g.margin) for g in gs if g.date == gs[-1].date]
    assert backtest(gs, 2005).predictions == backtest(flipped, 2005).predictions


def test_backtest_beats_a_guess_and_compares_with_closing_odds():
    r = backtest([replace(g, close=(2.0, 2.0)) for g in seasons()], 2005)
    assert r.games == r.market_games == 5 * 64 and r.stats_log_loss < r.base_log_loss
    assert r.gain_vs_market[0.7][0] > 0


def test_ties_train_the_model_but_are_not_graded():
    gs = seasons()
    tied = [replace(g, margin=0) if i == len(gs) - 1 else g for i, g in enumerate(gs)]
    assert backtest(tied, 2005).games == backtest(gs, 2005).games - 1


@pytest.fixture
def agent(tmp_path, monkeypatch):
    a = NFLAgent(tmp_path / "t.db")
    past = [replace(g, home=h, away=w) for g in seasons(2018, 8) for h, w in [(g.home, g.away)]]
    names = {"T0": "Bengals", "T1": "Ravens", "T2": "Broncos", "T3": "Patriots", "T4": "Jets", "T5": "Giants", "T6": "Lions", "T7": "Bears"}
    past = [replace(g, home=names[g.home], away=names[g.away]) for g in past]
    upcoming = [g for g in nflverse.parse(TEXT) if g.margin is None]
    monkeypatch.setattr(nflverse, "fetch", lambda: "")
    monkeypatch.setattr(nflverse, "parse", lambda text: past + upcoming)
    a.backfill()
    return a


EV = Event("nfl:401873156", "nfl", datetime(2027, 1, 1, 1, 15, tzinfo=timezone.utc), "Cincinnati Bengals", "Baltimore Ravens")


def test_agent_predicts_with_the_listed_quarterbacks(agent):
    n = len(agent.games())
    agent.refresh(date(2026, 12, 31))
    assert len(agent.games()) == n
    assert agent.stats(EV)["home"] > .6
    assert "Joe Burrow (Cincinnati Bengals)" in agent.assumptions(EV) and "Jacoby Brissett" in agent.assumptions(EV)
    assert "points" in agent.context(EV)


def test_a_game_missing_from_the_file_uses_the_last_starters(agent):
    e = replace(EV, id="nfl:999999")
    assert "q0 (Cincinnati Bengals)" in agent.assumptions(e) and 0 < agent.stats(e)["home"] < 1


def test_nfl_backfill_and_backtest_commands(agent, tmp_path, capsys):
    db = str(tmp_path / "t.db")
    main(["--db", db, "--sport", "nfl", "backfill"])
    main(["--db", db, "--sport", "nfl", "backtest"])
    assert "Matches predicted" in capsys.readouterr().out

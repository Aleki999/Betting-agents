import json, random
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from betting.agents.esports import EsportsAgent
from betting.esports_model import Match, backtest, series, train
from betting.feeds import esports
from betting.feeds.common import Listing, attach
from betting.models import Event, Quote
from betting.names import squad

FIX = json.loads((Path(__file__).parent / "fixtures/polymarket_esports.json").read_text())
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


# feed
def test_finished_matches_have_teams_maps_and_winner():
    a, b, lol = esports.parse_results(FIX["done"], "cs2")
    assert (a.home_name, a.away_name, a.home_maps, a.away_maps, a.best_of) == \
        ("KOMANDA", "Esport Academy Copenhagen", 2, 1, 3)
    assert a.home == "139741" and a.tier == 5 and a.home_won
    assert a.start == datetime(2026, 12, 28, 9, tzinfo=timezone.utc)  # scheduled, before the delay
    assert (lol.home_maps, lol.away_maps, lol.best_of, lol.home_won) == (2, 3, 5, False)


def test_undecided_match_is_not_a_result():
    assert esports.parse_results(FIX["void"], "cs2") == []
    assert esports.parse_results(FIX["open"], "cs2") == []


def test_outcome_of_one_event():
    assert esports.outcome(FIX["done"][0]) == "home"
    assert esports.outcome(FIX["done"][2]) == "away"
    assert esports.outcome(FIX["void"][0]) == "void"
    assert esports.outcome(FIX["open"][0]) is None


def test_pregame_price_is_the_last_one_before_the_start():
    def point(minutes, price, seconds=300):
        return {"timestamp": int((T0 + timedelta(minutes=minutes)).timestamp()), "price": price,
                "resolution_seconds": seconds}
    seen = [point(-300, .4), point(-20, .55), point(-2, .7), point(30, .99)]
    assert esports.price_before({"data": seen}, T0) == .55
    # The final result is added with resolution 0, sometimes stamped before the match.
    assert esports.price_before({"data": seen + [point(-15, 1.0, 0)]}, T0) == .55
    assert esports.price_before({"data": [point(-900, .4)]}, T0) is None


# model
def league(n=1500, seed=2, flat=None):
    rng, out = random.Random(seed), []
    skill = {str(i): (i - 7.5) * 50 for i in range(16)}
    for i in range(n):
        h, a = rng.sample(sorted(skill), 2)
        p = 1 / (1 + 10 ** ((skill[a] - skill[h]) / 400))
        hm = am = 0
        while max(hm, am) < 2:
            if rng.random() < p: hm += 1
            else: am += 1
        out.append(Match("cs2", str(i), T0 + timedelta(hours=5 * i), h, a, h, a, 3, hm, am, 3, "L", None, flat))
    return out


def test_series_probability():
    assert series(.5, 3) == pytest.approx(.5)
    assert series(.6, 1) == pytest.approx(.6)
    assert series(.6, 5) > series(.6, 3) > .6


def test_model_learns_skill_and_ignores_listing_order():
    m = train(league())
    p = m.predict("15", "0", 3, 3)
    assert p["home"] > .8 and sum(p.values()) == pytest.approx(1)
    assert m.predict("0", "15", 3, 3)["away"] == pytest.approx(p["home"])
    assert m.predict("new1", "new2", 3, 3)["home"] == pytest.approx(.5)


def test_backtest_beats_a_coin_and_a_flat_market():
    r = backtest(league(flat=.5))
    assert r.games > 500 and r.stats_log_loss < r.base_log_loss - .03
    assert r.market_games == r.games and r.gain_vs_market[0.7][0] > 0


def test_results_from_the_last_hours_are_not_used():
    from dataclasses import replace
    ms = league()
    late = [m for m in ms if ms[-1].start - m.start < timedelta(hours=12)]
    flipped = [replace(m, home_maps=m.away_maps, away_maps=m.home_maps) if m in late[:-1] else m for m in ms]
    assert backtest(ms).predictions[-1] == backtest(flipped).predictions[-1]


# matching and agent
def test_squad_names():
    assert squad("Team Liquid") == squad("Liquid") and squad("paiN Gaming") == squad("paiN")
    assert squad("B8 Academy") != squad("B8") and squad("ex-KRÜ Esports") == squad("ex-KRU")


def test_strict_matching_needs_both_teams_and_a_single_meeting():
    e = Event("cs2:1", "cs2", T0 + timedelta(hours=15), "Lynn Vision", "5star")
    again = Event("cs2:2", "cs2", T0 + timedelta(hours=20), "Lynn Vision", "5star")
    day = T0.date()
    ok = Listing("kalshi", day, {"5star": 4.0, "Lynn Vision Gaming": 1.2})
    half = Listing("kalshi", day, {"Lynn Vision": 1.2, "Other": 4.0})
    assert [q.outcome for q in attach([e], [ok, half], squad, strict=True)[e.id]] == ["home", "away"]
    assert attach([e, again], [ok], squad, strict=True) == {e.id: [], again.id: []}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(esports, "fetch_open", lambda game, now, until: FIX["open"])
    monkeypatch.setattr("betting.feeds.kalshi.fetch", lambda *a, **k: [])
    return EsportsAgent("cs2", tmp_path / "t.db")


def test_agent_lists_matches_with_polymarket_prices(agent):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    es = agent.upcoming(now, now + timedelta(hours=24))
    assert [e.home for e in es] == ["5star", "Morningstar"] and es[0].id.startswith("cs2:")
    assert es[0].title == "5star vs Lynn Vision"
    q, _ = agent.quotes(es)
    books = {(x.book, x.outcome) for x in q[es[0].id]}
    assert books == {("polymarket", "home"), ("polymarket", "away")}
    assert not agent.has_paid


def test_agent_stores_results_once_and_predicts(agent, monkeypatch):
    monkeypatch.setattr(esports, "fetch_closed", lambda game, day: FIX["done"][:2])
    agent.backfill(datetime(2026, 12, 28).date(), datetime(2026, 12, 29).date())
    assert len(agent.matches()) == 2 and not agent.ready()
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    e = agent.upcoming(now, now + timedelta(hours=24))[0]
    p = agent.stats(e)
    assert sum(p.values()) == pytest.approx(1) and p["away"] > .5  # Lynn Vision won its last match
    assert "1 past match" in agent.assumptions(e)


def test_old_matches_without_an_id_join_the_same_team(agent):
    ms = [Match("cs2", "1", T0, "b8", "liquid", "B8", "Liquid", 3, 2, 0, None, "", None, None),
          Match("cs2", "2", T0, "77", "5", "B8", "Other", 3, 2, 0, 1, "", None, None)]
    agent.store(ms)
    assert [m.home for m in agent.matches()] == ["77", "77"]


def test_american_titles_keep_the_at_form():
    assert Event("nhl:1", "nhl", T0, "Boston Bruins", "Dallas Stars").title == "Dallas Stars at Boston Bruins"

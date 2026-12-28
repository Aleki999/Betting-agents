import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import pytest
from betting.books import book_table, value_now
from betting.feeds import kalshi, polymarket
from betting.feeds.common import DRAW, Listing, attach
from betting.models import Bet, Event, Quote
from betting.names import club
from betting.sheet import render
from betting.store import Store

FIX = Path(__file__).parent / "fixtures"
START = datetime(2026, 12, 29, 19, 30, tzinfo=timezone.utc)
EV = Event("soccer:epl:1", "soccer", START, "Tottenham Hotspur", "Brighton & Hove Albion")


def three(book, h, d, a):
    return [Quote(book, "home", h), Quote(book, "draw", d), Quote(book, "away", a)]


def test_kalshi_three_way_uses_team_names_and_draw():
    got = kalshi.parse(json.loads((FIX / "kalshi_multi.json").read_text()), outcomes=3, by_name=True)
    assert {frozenset(x.odds) for x in got} == {
        frozenset({"Manchester United", "Newcastle", DRAW}), frozenset({"Bremen", "Union Berlin", DRAW})}


def test_kalshi_two_way_by_name():
    [nfl] = kalshi.parse(json.loads((FIX / "kalshi_multi.json").read_text()), outcomes=2, by_name=True)
    assert set(nfl.odds) == {"New England", "Denver"} and nfl.day == date(2027, 1, 3)


def test_polymarket_joins_the_three_yes_no_markets():
    [x] = polymarket.parse(json.loads((FIX / "polymarket_soccer.json").read_text()))
    assert set(x.odds) == {"Tottenham Hotspur FC", "Brighton & Hove Albion FC", DRAW}
    assert 0.98 < sum(1 / o for o in x.odds.values()) < 1.1


def test_polymarket_drops_a_match_missing_one_market():
    data = json.loads((FIX / "polymarket_soccer.json").read_text())
    data[0]["markets"].pop()
    assert polymarket.parse(data) == []


@pytest.mark.parametrize("a,b", [
    ("Man United", "Manchester United FC"), ("Nott'm Forest", "Nottingham Forest"),
    ("Ath Madrid", "Club Atlético de Madrid"), ("Ath Bilbao", "Athletic Club"),
    ("M'gladbach", "Borussia Mönchengladbach"), ("Inter", "Internazionale"),
    ("Milan", "AC Milan"), ("Paris SG", "Paris Saint-Germain FC"), ("FC Koln", "1. FC Köln"),
    ("Wolves", "Wolverhampton Wanderers"), ("Sociedad", "Real Sociedad de Fútbol"),
    ("Brighton", "Brighton & Hove Albion FC"), ("Bremen", "SV Werder Bremen"),
])
def test_spellings_of_a_club_agree(a, b):
    assert club(a) == club(b)


def test_similar_clubs_stay_apart():
    for a, b in [("Manchester City", "Manchester United"), ("Inter Milan", "AC Milan"),
                 ("Atletico Madrid", "Real Madrid"), ("Paris FC", "Paris Saint-Germain")]:
        assert club(a) != club(b)


def test_attach_matches_when_one_spelling_is_unknown():
    item = Listing("x", date(2026, 12, 29), {"Tottenham": 3.0, "Seagulls": 2.5, DRAW: 3.4})
    got = attach([EV], [item], club)[EV.id]
    assert {q.outcome: q.odds for q in got} == {"home": 3.0, "away": 2.5, "draw": 3.4}


def test_attach_rejects_another_known_team_or_another_day():
    other = Event("soccer:epl:2", "soccer", START, "Hull City", "Leeds United")
    wrong = Listing("x", date(2026, 12, 29), {"Tottenham": 3.0, "Leeds": 2.5, DRAW: 3.4})
    late = Listing("x", date(2026, 12, 30), {"Tottenham": 3.0, "Brighton": 2.5, DRAW: 3.4})
    assert attach([EV, other], [wrong, late], club) == {EV.id: [], other.id: []}


def test_draw_value_is_named_and_scored(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_event(EV)
    quotes = three("pinnacle", 3.0, 3.3, 2.5) + three("mine", 2.9, 3.9, 2.4)
    [v] = value_now([EV], {EV.id: quotes}, {"mine"})
    assert v.team == "Draw"
    s.add_quotes(EV.id, quotes, START - timedelta(hours=5))
    s.settle(EV.id, "draw")
    t = book_table(s, "soccer", {"mine"})["mine"]
    assert t.value_bets == 1 and t.returns == [pytest.approx(2.9)]


def test_book_without_a_draw_price_is_left_out(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_event(EV)
    s.add_quotes(EV.id, three("pinnacle", 3.0, 3.3, 2.5) + [Quote("mine", "home", 9), Quote("mine", "away", 9)],
                 START - timedelta(hours=5))
    assert book_table(s, "soccer", {"mine"}) == {}


def test_sheet_shows_the_draw(tmp_path):
    s = Store(tmp_path / "t.db")
    now = START - timedelta(hours=5)
    s.add_event(EV)
    s.add_quotes(EV.id, three("mine", 3.0, 3.9, 2.4), now)
    s.add_prediction(EV.id, "A", {"home": .3, "draw": .3, "away": .4}, now)
    s.add_bet(Bet(EV.id, "draw", "mine", 3.9, 10, .3), "A", now)
    text = render(s, "soccer", now, START, {"mine"})
    assert "did not beat A on past seasons" in text
    assert "| Version | Tottenham Hotspur | Draw | Brighton & Hove Albion |" in text
    assert "30.0%, bet at 3.43+ | 30.0%, bet at 3.43+ | 40.0%, bet at 2.57+ | Draw 3.90 mine" in text

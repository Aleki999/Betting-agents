import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import pytest
from betting.agents.nfl import NFLAgent
from betting.agents.soccer import SoccerAgent
from betting.feeds import espn, football_data
from betting.feeds.common import DRAW, Listing
from betting.models import Event

FIX = Path(__file__).parent / "fixtures"
ESPN = json.loads((FIX / "espn.json").read_text())
NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)


@pytest.fixture
def scoreboard(monkeypatch):
    asked = []

    def fetch(path, day):
        asked.append((path, day))
        key = {("soccer/eng.1", date(2026, 12, 27)): "epl_done", ("soccer/eng.1", date(2026, 12, 29)): "epl_next",
               ("football/nfl", date(2026, 12, 27)): "nfl_done"}.get((path, day))
        return ESPN[key] if key else {"events": []}
    monkeypatch.setattr(espn, "fetch", fetch)
    return asked


def test_football_data_rows_become_matches():
    ms = football_data.parse((FIX / "football_data.csv").read_text(), "epl", 2026)
    assert len(ms) == 3
    m = ms[0]
    assert m.league == "epl" and m.home_shots is not None and all(1 < o < 50 for o in m.close)


def test_football_data_prefers_the_sharpest_closing_price():
    head = "Date,HomeTeam,AwayTeam,FTHG,FTAG,HST,AST,PSCH,PSCD,PSCA,AvgCH,AvgCD,AvgCA\n"
    a, b, c = football_data.parse(head + "21/12/2024,Arsenal,Chelsea,1,0,5,2,2.0,3.5,4.0,1.9,3.4,3.9\n"
                                  "22/12/24,Leeds,Chelsea,1,0,,,,,,1.9,3.4,3.9\n"
                                  "23/12/2024,Leeds,Arsenal,1,1,4,4,,,,,,\n,,,,,,,,,,,,\n", "epl", 2024)
    assert (a.close, b.close, c.close) == ((2.0, 3.5, 4.0), (1.9, 3.4, 3.9), None)
    assert b.home_shots is None and b.date == date(2024, 12, 22)


def test_soccer_upcoming_only_lists_chosen_leagues(tmp_path, scoreboard):
    a = SoccerAgent(tmp_path / "t.db", leagues=["epl"])
    es = a.upcoming(NOW, NOW + timedelta(hours=24))
    assert len(es) == 3 and es[0].id.startswith("soccer:epl:") and es[0].start.tzinfo
    assert {p for p, _ in scoreboard} == {"soccer/eng.1"}


def test_soccer_results(tmp_path, scoreboard):
    a = SoccerAgent(tmp_path / "t.db")
    def ev(i, h): return Event(f"soccer:epl:{i}", "soccer", datetime(2026, 12, 27, h, tzinfo=timezone.utc), "x", "y")
    assert a.result(ev(401878736, 14), NOW) == "away"
    assert a.result(ev(401878735, 19), NOW) == "draw"
    assert a.result(ev(1, 19), NOW) is None
    assert a.result(ev(1, 19), NOW + timedelta(days=3)) == "void"


def test_nfl_result_and_tie(tmp_path, scoreboard):
    a = NFLAgent(tmp_path / "t.db")
    late = Event("nfl:401873154", "nfl", datetime(2026, 12, 28, 1, 20, tzinfo=timezone.utc), "Dallas Cowboys", "Jacksonville Jaguars")
    assert a.result(late, NOW) == "away"
    assert not a.predicts and SoccerAgent(tmp_path / "t.db").predicts


def test_postponed_match_is_void():
    e = json.loads(json.dumps(ESPN["epl_next"]["events"][0]))
    e["status"]["type"]["name"] = "STATUS_POSTPONED"
    [g] = espn.parse({"events": [e]})
    assert g.off


def test_paid_prices_are_skipped_when_not_wanted_or_no_match_in_the_league(tmp_path, monkeypatch):
    used = []
    monkeypatch.setattr("betting.feeds.odds_api.fetch", lambda key, sport, regions: used.append(sport) or [
        Listing("betano_ca_on", date(2026, 12, 29), {"Hull": 3.0, "Leeds": 2.0, DRAW: 3.0})])
    monkeypatch.setattr("betting.feeds.kalshi.fetch", lambda *a, **k: [])
    monkeypatch.setattr("betting.feeds.polymarket.fetch", lambda *a, **k: [])
    a = SoccerAgent(tmp_path / "t.db", "key", leagues=["epl", "laliga"], paid={"epl", "laliga"})
    e = Event("soccer:epl:1", "soccer", datetime(2026, 12, 29, 19, tzinfo=timezone.utc), "Hull City", "Leeds United")
    q, _ = a.quotes([e])
    assert used == ["soccer_epl"] and len(q[e.id]) == 3
    a.quotes([e], paid=False)
    assert used == ["soccer_epl"]
    SoccerAgent(tmp_path / "t.db", "key", leagues=["epl"], paid=set()).quotes([e])
    assert used == ["soccer_epl"]


def test_nfl_prices_from_every_spelling(tmp_path, monkeypatch):
    day = date(2027, 1, 3)
    monkeypatch.setattr("betting.feeds.kalshi.fetch", lambda *a, **k: [
        Listing("kalshi", day, {"Tampa Bay": 2.8, "Los Angeles R": 1.5}), Listing("kalshi", day, {"New York G": 2.8, "Dallas": 1.5})])
    monkeypatch.setattr("betting.feeds.polymarket.fetch", lambda *a, **k: [Listing("polymarket", day, {"Rams": 1.5, "Buccaneers": 2.8})])
    e = Event("nfl:1", "nfl", datetime(2027, 1, 3, 18, tzinfo=timezone.utc), "Tampa Bay Buccaneers", "Los Angeles Rams")
    q, _ = NFLAgent(tmp_path / "t.db").quotes([e])
    assert {(x.book, x.outcome, x.odds) for x in q[e.id]} == {
        ("kalshi", "home", 2.8), ("kalshi", "away", 1.5), ("polymarket", "home", 2.8), ("polymarket", "away", 1.5)}


def test_soccer_history_is_stored_once(tmp_path, monkeypatch):
    text = (FIX / "football_data.csv").read_text()
    monkeypatch.setattr(football_data, "fetch", lambda code, season: text)
    a = SoccerAgent(tmp_path / "t.db", leagues=["epl"])
    a.backfill(2026, date(2026, 12, 28)); a.backfill(2026, date(2026, 12, 28))
    assert len(a.matches()) == 3

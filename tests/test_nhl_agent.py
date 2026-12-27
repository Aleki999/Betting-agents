import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import pytest
from betting.agents.nhl import NHLAgent, team_code
from betting.feeds import http
from betting.feeds.common import Listing
from betting.models import Event

FIX = Path(__file__).parent / "fixtures"
START = datetime(2026, 12, 28, 0, tzinfo=timezone.utc)
EV = Event("nhl:2026020615", "nhl", START, "Montreal Canadiens", "Dallas Stars")


@pytest.mark.parametrize("name,code", [
    ("NJ", "NJD"), ("LA", "LAK"), ("SJ", "SJS"), ("TB", "TBL"), ("MTL", "MTL"), ("UTA", "UTA"),
    ("Montréal Canadiens", "MTL"), ("St Louis Blues", "STL"), ("St. Louis Blues", "STL"),
    ("New York Rangers", "NYR"), ("Utah Mammoth", "UTA"), ("Laval Rocket", None)])
def test_team_names_from_every_source(name, code):
    assert team_code(name) == code


def agent(tmp_path, listings):
    a = NHLAgent(tmp_path / "t.db")
    a.sources = {k: (lambda v=v: v) for k, v in listings.items()}
    return a


def test_quotes_attach_to_the_right_day(tmp_path):
    a = agent(tmp_path, {"kalshi": [
        Listing("kalshi", date(2026, 12, 27), {"DAL": 1.8, "MTL": 2.0}),
        Listing("kalshi", date(2026, 12, 28), {"DAL": 1.1, "MTL": 9.0})]})
    q, warnings = a.quotes([EV])
    assert {(x.outcome, x.odds) for x in q[EV.id]} == {("home", 2.0), ("away", 1.8)}
    assert warnings == []


def test_one_feed_down_does_not_stop_the_others(tmp_path):
    a = agent(tmp_path, {"kalshi": [Listing("kalshi", date(2026, 12, 27), {"DAL": 1.8, "MTL": 2.0})]})
    def down(): raise http.FeedError("polymarket: HTTP 500")
    a.sources["polymarket"] = down
    q, warnings = a.quotes([EV])
    assert len(q[EV.id]) == 2 and warnings == ["polymarket: HTTP 500"]


def score(state="OFF", sched="OK", gid=2026020615):
    return {"games": [{"id": gid, "season": 20262027, "gameType": 2, "gameDate": "2026-12-27",
                       "startTimeUTC": "2026-12-28T00:00:00Z", "gameState": state, "gameScheduleState": sched,
                       "homeTeam": {"abbrev": "MTL", "score": 4, "sog": 30},
                       "awayTeam": {"abbrev": "DAL", "score": 3, "sog": 31}}]}


@pytest.mark.parametrize("payload,hours,expected", [
    (score(), 4, "home"), (score("LIVE"), 2, None), (score("FUT", "PPD"), 4, "void"),
    ({"games": []}, 4, None), ({"games": []}, 49, "void")])
def test_result(tmp_path, monkeypatch, payload, hours, expected):
    monkeypatch.setattr("betting.feeds.nhl.fetch_score", lambda day: payload)
    assert agent(tmp_path, {}).result(EV, START + timedelta(hours=hours)) == expected


def test_backfill_keeps_finished_months_when_a_later_one_fails(tmp_path, monkeypatch):
    def fetch(day):
        if day.month == 12:
            raise http.FeedError("api-web.nhle.com: HTTP 500")
        return {"games": []} if day != date(2026, 11, 3) else score()
    monkeypatch.setattr("betting.feeds.nhl.fetch_score", fetch)
    a = agent(tmp_path, {})
    with pytest.raises(http.FeedError):
        a.backfill(date(2026, 11, 1), date(2026, 12, 5))
    assert len(a.games()) == 1

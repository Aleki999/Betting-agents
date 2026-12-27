import json
from datetime import date, datetime, timezone
from pathlib import Path
import pytest, requests
from betting.feeds import http, kalshi, nhl, odds_api, polymarket

FIX = Path(__file__).parent / "fixtures"
load = lambda n: json.loads((FIX / n).read_text())


def test_kalshi_prices_include_the_trading_fee():
    [l] = [l for l in kalshi.parse(load("kalshi.json")["markets"]) if "MTL" in l.odds]
    assert (l.book, l.day) == ("kalshi", date(2026, 12, 27))
    ask = 0.48
    assert l.odds["MTL"] == pytest.approx(1 / (ask + 0.07 * ask * (1 - ask)))
    assert set(l.odds) == {"MTL", "DAL"}


def test_kalshi_skips_games_without_a_tight_two_sided_price():
    ms = [m for m in load("kalshi.json")["markets"] if "DALMTL" in m["ticker"]]
    assert kalshi.parse([{**ms[0], "yes_bid_dollars": "0.2000"}, ms[1]]) == []
    assert kalshi.parse([{**ms[0], "yes_ask_dollars": "0.0000"}, ms[1]]) == []
    assert kalshi.parse(ms[:1]) == []


def pm(**over):
    m = {"question": "a vs. b", "outcomes": '["Dallas Stars", "Montreal Canadiens"]', "bestBid": 0.51,
         "bestAsk": 0.53, "sportsMarketType": "moneyline", "acceptingOrders": True, "feesEnabled": True,
         "feeSchedule": {"exponent": 1, "rate": 0.05}, **over}
    return [{"slug": "nhl-dal-mon-2026-12-27", "eventDate": "2026-12-27", "markets": [m]}]


def test_polymarket_moneyline_prices_both_teams():
    [l] = polymarket.parse(pm())
    assert (l.book, l.day) == ("polymarket", date(2026, 12, 27))
    assert l.odds["Dallas Stars"] == pytest.approx(1 / (0.53 + 0.05 * 0.53 * 0.47))
    assert l.odds["Montreal Canadiens"] == pytest.approx(1 / (0.49 + 0.05 * 0.49 * 0.51))


def test_polymarket_ignores_closed_wide_and_other_markets():
    assert polymarket.parse(load("polymarket_closed.json")) == []
    assert polymarket.parse(pm(bestBid=0.2)) == []
    assert polymarket.parse(pm(sportsMarketType="totals")) == []
    assert polymarket.parse(pm(bestBid=None)) == []


def test_odds_api_reads_moneylines_and_ignores_lay_prices():
    [l] = odds_api.parse(load("odds_api.json"))
    assert l.book == "betmgm_ca_on" and l.day == date(2026, 12, 27)
    assert l.odds == {"Dallas Stars": 1.87, "Montréal Canadiens": 2.05}


def test_nhl_schedule_and_results():
    g = nhl.parse_schedule(load("nhl_schedule.json"))[0]
    assert (g.id, g.away, g.home) == (2026020612, "PHI", "CHI")
    assert g.start == datetime(2026, 12, 27, 20, tzinfo=timezone.utc)
    r = nhl.parse_results(load("nhl_score.json"))
    g = next(x for x in r if x.id == 2026020590)
    assert (g.home, g.away, g.home_goals, g.away_goals, g.home_shots) == ("TBL", "STL", 1, 2, 30)


def test_nhl_results_skip_unfinished_and_preseason():
    d = load("nhl_score.json")
    d["games"][0]["gameState"] = "LIVE"
    d["games"][1]["gameType"] = 1
    assert len(nhl.parse_results(d)) == len(d["games"]) - 2


def test_errors_never_show_the_api_key(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("https://api.the-odds-api.com/?apiKey=SECRET")
    monkeypatch.setattr(http.session, "get", boom)
    with pytest.raises(http.FeedError) as e:
        odds_api.fetch("SECRET", "icehockey_nhl", ["ca"])
    assert "SECRET" not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


class Reply:
    def __init__(self, status, headers=None):
        self.status_code, self.headers, self.ok = status, headers or {}, status == 200

    def json(self):
        return {"done": True}


def test_waits_as_long_as_a_throttling_server_asks(monkeypatch):
    replies = [Reply(429, {"x-ratelimit-reset": "2.5"}), Reply(429, {"Retry-After": "4"}), Reply(200)]
    waits = []
    monkeypatch.setattr(http.session, "get", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(http.time, "sleep", waits.append)
    assert http.get_json("https://x.test/a") == {"done": True}
    assert waits == [2.5, 4.0]


def test_gives_up_on_endless_throttling(monkeypatch):
    monkeypatch.setattr(http.session, "get", lambda *a, **k: Reply(429))
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    with pytest.raises(http.FeedError, match="429"):
        http.get_json("https://x.test/a")


def test_long_waits_are_not_accepted(monkeypatch):
    monkeypatch.setattr(http.session, "get", lambda *a, **k: Reply(429, {"Retry-After": "86400"}))
    monkeypatch.setattr(http.time, "sleep", lambda s: pytest.fail("should not wait a day"))
    with pytest.raises(http.FeedError, match="429"):
        http.get_json("https://x.test/a")

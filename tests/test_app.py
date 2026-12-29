import json, threading, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
import pytest
from betting.app import agent_data, make_server
from betting.models import Bet, Event, Quote
from betting.store import Store

NOW = datetime(2026, 12, 28, 18, tzinfo=timezone.utc)
MINE = ["miseojeu_ca_qc"]


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "t.db"
    s = Store(path)
    early = NOW - timedelta(hours=30)
    old = Event("nhl:1", "nhl", NOW - timedelta(hours=20), "Boston Bruins", "Dallas Stars")
    new = Event("nhl:2", "nhl", NOW + timedelta(hours=5), "Montreal Canadiens", "<b>Ottawa</b>")
    for e, t in ((old, early), (new, NOW - timedelta(hours=1))):
        s.add_event(e)
        s.add_quotes(e.id, [Quote("pinnacle", "home", 1.95), Quote("pinnacle", "away", 1.95),
                            Quote("miseojeu_ca_qc", "home", 2.2), Quote("miseojeu_ca_qc", "away", 1.7)], t)
        for v, p in (("A", .5), ("B", .52)):
            s.add_prediction(e.id, v, {"home": p, "away": 1 - p}, t, "expected starters: X" if v == "B" else "")
        s.add_bet(Bet(e.id, "home", "miseojeu_ca_qc", 2.2, 10.0, .52), "B", t)
    s.settle("nhl:1", "home")
    s.add_quotes("nhl:2", [Quote("kalshi", "home", 1.96), Quote("kalshi", "away", 1.96)], NOW)  # free check, no book
    s.db.close()
    return path


def test_page_data_for_one_agent(db):
    d = agent_data(db, "nhl", MINE, NOW)
    g, = d["upcoming"]
    assert g["title"] == "<b>Ottawa</b> at Montreal Canadiens" and [s["name"] for s in g["sides"]] == ["Montreal Canadiens", "<b>Ottawa</b>"]
    b = next(v for v in g["versions"] if v["version"] == "B")
    assert b["note"] == "expected starters: X" and b["bet"]["stake"] == 10 and b["bet"]["yours"] and b["probs"][0] == pytest.approx(.52)
    assert b["min_odds"][0] == pytest.approx(1.03 / .52, abs=.01)
    r, = d["results"]
    assert r["winner"] == "Boston Bruins" and r["bets"] == {"B": 12.0}
    assert d["versions"]["B"]["profit"] == 12.0 and d["versions"]["B"]["bankroll"] == 1012.0
    v, = d["value"]
    assert v["book"] == "miseojeu_ca_qc" and v["value"] == pytest.approx(.10) and v["seen"].startswith("2026-12-28T17")
    assert d["books"][0]["games"] == 2
    json.dumps(d, allow_nan=False)


def test_agents_do_not_mix(db):
    d = agent_data(db, "soccer", MINE, NOW)
    assert d["upcoming"] == d["results"] == d["value"] == d["books"] == []
    assert not agent_data(db, "nhl", ["bet365_ca_on"], NOW)["upcoming"][0]["versions"][1]["bet"]["yours"]
    assert agent_data(db, "nfl", MINE, NOW)["predicts"] is False


def test_server_is_local_and_read_only(db):
    srv = make_server(db, MINE, 0)
    assert srv.server_address[0] == "127.0.0.1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def status(path, host=None, method="GET"):
        req = urllib.request.Request(base + path, headers={"Host": host} if host else {}, method=method)
        try:
            with opener.open(req) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""
    code, page = status("/")
    assert code == 200 and "<title>Betting agents</title>" in page
    assert json.loads(status("/api/nhl")[1])["key"] == "nhl"
    assert status("/api/../config")[0] == 404 and status("/api/nope")[0] == 404
    assert status("/api/nhl", host="evil.example")[0] == 403  # another site pointing its name here
    assert status("/api/nhl", method="POST")[0] == 501
    srv.shutdown()

import pytest
from betting.cli import load_closing, main


def test_closing_odds_csv_uses_team_names_from_any_source(tmp_path):
    f = tmp_path / "o.csv"
    f.write_text("date,home,away,home_odds,away_odds\n2025-01-02,Montréal Canadiens,TBL,2.1,1.8\n")
    assert load_closing(f) == {("2025-01-02", "MTL", "TBL"): (2.1, 1.8)}


def test_closing_odds_csv_rejects_unknown_team_and_american_odds(tmp_path):
    f = tmp_path / "o.csv"
    f.write_text("date,home,away,home_odds,away_odds\n2025-01-02,Nowhere,TBL,2.1,1.8\n")
    with pytest.raises(SystemExit, match="line 2"):
        load_closing(f)
    f.write_text("date,home,away,home_odds,away_odds\n2025-01-02,MTL,TBL,110,-130\n")
    with pytest.raises(SystemExit, match="decimal"):
        load_closing(f)


def test_report_on_empty_ledger(tmp_path, capsys):
    main(["--db", str(tmp_path / "t.db"), "report"])
    assert "not enough data" in capsys.readouterr().out


def test_picks_before_backfill_explains_what_to_do(tmp_path):
    with pytest.raises(SystemExit, match="backfill"):
        main(["--db", str(tmp_path / "t.db"), "picks", "--no-research"])


def test_compare_without_a_key_says_what_is_needed(tmp_path, monkeypatch):
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ODDS_API_KEY"):
        main(["--db", str(tmp_path / "t.db"), "--sport", "nhl", "compare"])


def test_compare_prints_books_and_value(tmp_path, monkeypatch, capsys):
    from datetime import datetime, timedelta, timezone
    from betting.agents.nhl import NHLAgent
    from betting.models import Event, Quote
    ev = Event("nhl:1", "nhl", datetime.now(timezone.utc) + timedelta(hours=3), "Boston Bruins", "Dallas Stars")
    q = [Quote(b, o, p) for b, h, a in (("pinnacle", 1.95, 1.95), ("betano_ca_on", 2.1, 1.8))
         for o, p in (("home", h), ("away", a))]
    monkeypatch.setenv("ODDS_API_KEY", "x")
    monkeypatch.setattr(NHLAgent, "upcoming", lambda self, now, until: [ev])
    monkeypatch.setattr(NHLAgent, "quotes", lambda self, events, paid=True: ({"nhl:1": q}, []))
    main(["--db", str(tmp_path / "t.db"), "--sport", "nhl", "compare"])
    out = capsys.readouterr().out
    assert "Boston Bruins" in out and "2.10 at betano_ca_on" in out and "+5.0%" in out


@pytest.fixture
def two_sports(monkeypatch):
    """NHL is down; NFL has one game with a generous price."""
    from datetime import datetime, timedelta, timezone
    from betting.agents.nfl import NFLAgent
    from betting.agents.nhl import NHLAgent
    from betting.agents.soccer import SoccerAgent
    from betting.feeds.http import FeedError
    from betting.models import Event, Quote
    ev = Event("nfl:1", "nfl", datetime.now(timezone.utc) + timedelta(minutes=30), "Denver Broncos", "New York Jets")
    q = [Quote(b, o, p) for b, h, a in (("pinnacle", 1.95, 1.95), ("betano_ca_on", 2.1, 1.8))
         for o, p in (("home", h), ("away", a))]
    paid_calls = []

    def down(self, now, until):
        raise FeedError("api-web.nhle.com: HTTP 503")

    def quotes(self, events, paid=True):
        paid_calls.append(paid)
        return {"nfl:1": q}, []
    monkeypatch.setenv("ODDS_API_KEY", "x")
    monkeypatch.setattr(NHLAgent, "upcoming", down)
    monkeypatch.setattr(SoccerAgent, "upcoming", lambda self, now, until: [])
    monkeypatch.setattr(NFLAgent, "upcoming", lambda self, now, until: [ev])
    monkeypatch.setattr(NFLAgent, "quotes", quotes)
    return paid_calls


def test_one_sport_failing_does_not_stop_the_others(tmp_path, two_sports, capsys):
    main(["--db", str(tmp_path / "t.db"), "compare"])
    out = capsys.readouterr().out
    assert "Denver Broncos" in out and "NHL: api-web.nhle.com: HTTP 503" in out


def test_snapshots_never_spend_credits(tmp_path, two_sports):
    db = str(tmp_path / "t.db")
    main(["--db", db, "--sport", "nfl", "compare"])
    main(["--db", db, "--sport", "nfl", "snapshot"])
    assert two_sports == [True, False]


def test_nfl_picks_need_past_games(tmp_path):
    with pytest.raises(SystemExit, match="No past games"):
        main(["--db", str(tmp_path / "t.db"), "--sport", "nfl", "picks", "--no-research"])


def test_a_mistyped_league_is_reported(tmp_path):
    c = tmp_path / "c.toml"
    c.write_text('soccer_leagues = ["eplx"]\n')
    with pytest.raises(SystemExit, match="eplx"):
        main(["--db", str(tmp_path / "t.db"), "--config", str(c), "report"])


def test_esports_backfill_starts_where_polymarket_does(tmp_path, monkeypatch, capsys):
    from betting.agents.esports import EsportsAgent
    calls = []
    monkeypatch.setattr(EsportsAgent, "backfill", lambda self, first, last: calls.append((self.key, str(first))) or 7)
    db = str(tmp_path / "t.db")
    main(["--db", db, "--sport", "lol", "backfill"])
    main(["--db", db, "--sport", "cs2", "backfill", "--since", "2026"])
    assert calls == [("lol", "2025-09-01"), ("cs2", "2026-01-01")]
    assert "LOL: stored 7 matches" in capsys.readouterr().out


def test_esports_price_download_is_per_sport(tmp_path, monkeypatch, capsys):
    from betting.agents.esports import EsportsAgent
    monkeypatch.setattr(EsportsAgent, "backfill_prices", lambda self: 5)
    main(["--db", str(tmp_path / "t.db"), "--sport", "cs2", "market-history"])
    assert "CS2: added prices for 5 matches" in capsys.readouterr().out


def test_compare_skips_esports(tmp_path, monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", "x")
    with pytest.raises(SystemExit, match="LOL"):
        main(["--db", str(tmp_path / "t.db"), "--sport", "lol", "compare"])


@pytest.fixture
def one_nhl_game(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from betting.agents.nhl import NHLAgent
    from betting.models import Event, Quote
    from betting.research import Forecast
    ev = Event("nhl:1", "nhl", datetime.now(timezone.utc) + timedelta(hours=2), "Boston Bruins", "Dallas Stars")
    q = [Quote("pinnacle", o, 1.95) for o in ("home", "away")]
    for name, value in {"upcoming": lambda self, a, b: [ev], "quotes": lambda self, e, paid=True: ({"nhl:1": q}, []),
                        "ready": lambda self: True, "refresh": lambda self, d: None,
                        "stats": lambda self, e: {"home": .5, "away": .5}, "context": lambda self, e: "",
                        "assumptions": lambda self, e: ""}.items():
        monkeypatch.setattr(NHLAgent, name, value)
    monkeypatch.chdir(tmp_path)

    class Fake:
        budget = None
        calls = 0

        def forecast(self, event, base, context):
            Fake.calls += 1
            return Forecast({"home": .55, "away": .45}, "Starter out")
    monkeypatch.setattr("betting.cli.make_researcher", lambda *a: Fake())
    return Fake


def test_research_runs_only_for_chosen_sports(tmp_path, one_nhl_game, capsys):
    (tmp_path / "off.toml").write_text("research = []\n")
    main(["--db", "off.db", "--config", "off.toml", "--sport", "nhl", "picks"])
    assert one_nhl_game.calls == 0
    main(["--db", "on.db", "--config", "none.toml", "--sport", "nhl", "picks"])
    assert one_nhl_game.calls == 1 and "| C |" in capsys.readouterr().out


def test_nfl_is_researched_by_default(tmp_path, one_nhl_game, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from betting.agents.nfl import NFLAgent
    from betting.models import Event, Quote
    ev = Event("nfl:1", "nfl", datetime.now(timezone.utc) + timedelta(days=3), "Denver Broncos", "New York Jets")
    q = [Quote("pinnacle", o, 1.95) for o in ("home", "away")]
    for name, value in {"upcoming": lambda self, a, b: [ev] if ev.start <= b else [], "ready": lambda self: True,
                        "quotes": lambda self, e, paid=True: ({"nfl:1": q}, []), "refresh": lambda self, d: None,
                        "stats": lambda self, e: {"home": .5, "away": .5}, "context": lambda self, e: "",
                        "assumptions": lambda self, e: ""}.items():
        monkeypatch.setattr(NFLAgent, name, value)
    main(["--db", "t.db", "--sport", "nfl", "try-research"])  # finds a game later in the week
    assert one_nhl_game.calls == 1
    main(["--db", "t.db", "--sport", "nfl", "picks", "--hours", "100"])
    assert one_nhl_game.calls == 2


def test_try_research_records_nothing(tmp_path, one_nhl_game, capsys):
    from betting.store import Store
    main(["--db", "t.db", "--sport", "nhl", "try-research"])
    out = capsys.readouterr().out
    assert "Starter out" in out and "Boston Bruins" in out and one_nhl_game.calls == 1
    assert not Store("t.db").has_prediction("nhl:1")


def test_picks_can_skip_a_sport(tmp_path, one_nhl_game, monkeypatch):
    from betting.agents.soccer import SoccerAgent
    monkeypatch.setattr(SoccerAgent, "ready", lambda self: True)
    monkeypatch.setattr(SoccerAgent, "refresh", lambda self, d: None)
    monkeypatch.setattr(SoccerAgent, "upcoming", lambda self, a, b: [])
    main(["--db", "t.db", "picks", "--no-research", "--skip", "nhl"])
    assert not list((tmp_path / "reports").glob("nhl*")) and list((tmp_path / "reports").glob("soccer*"))

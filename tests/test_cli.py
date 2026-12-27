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
        main(["--db", str(tmp_path / "t.db"), "compare"])


def test_compare_prints_books_and_value(tmp_path, monkeypatch, capsys):
    from datetime import datetime, timedelta, timezone
    from betting.agents.nhl import NHLAgent
    from betting.models import Event, Quote
    ev = Event("nhl:1", "nhl", datetime.now(timezone.utc) + timedelta(hours=3), "Boston Bruins", "Dallas Stars")
    q = [Quote(b, o, p) for b, h, a in (("pinnacle", 1.95, 1.95), ("betano_ca_on", 2.1, 1.8))
         for o, p in (("home", h), ("away", a))]
    monkeypatch.setenv("ODDS_API_KEY", "x")
    monkeypatch.setattr(NHLAgent, "upcoming", lambda self, now, until: [ev])
    monkeypatch.setattr(NHLAgent, "quotes", lambda self, events: ({"nhl:1": q}, []))
    main(["--db", str(tmp_path / "t.db"), "compare"])
    out = capsys.readouterr().out
    assert "Boston Bruins" in out and "2.10 at betano_ca_on" in out and "+5.0%" in out

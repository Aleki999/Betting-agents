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

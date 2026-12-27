from datetime import date, datetime, timezone
import pytest
from betting.feeds import kalshi_history as kh

START = datetime(2026, 12, 27, 3, tzinfo=timezone.utc)


def market(team, event="KXNHLGAME-26DEC26UTALA"):
    return {"ticker": f"{event}-{team}", "event_ticker": event,
            "expected_expiration_time": "2026-12-27T06:00:00Z"}


def candle(hours_after_start, bid, ask, suffix="_dollars"):
    return {"end_period_ts": int(START.timestamp()) + int(hours_after_start * 3600),
            "yes_bid": {f"close{suffix}": bid}, "yes_ask": {f"close{suffix}": ask}}


def test_home_team_and_start_come_from_the_ticker():
    [g] = kh.past_games([market("LA"), market("UTA")])
    assert (g.ticker, g.day, g.home, g.away, g.start) == (
        "KXNHLGAME-26DEC26UTALA-LA", date(2026, 12, 26), "LA", "UTA", START)


def test_closing_price_is_the_last_one_before_the_start():
    cs = [candle(-1, "0.5000", "0.5200"), candle(0, "0.5400", "0.5600"), candle(1, "0.9000", "0.9200")]
    assert kh.closing_probability(cs, START) == pytest.approx(0.55)


def test_archive_field_names_work_too():
    assert kh.closing_probability([candle(0, "0.40", "0.42", "")], START) == pytest.approx(0.41)


def test_no_usable_price():
    assert kh.closing_probability([candle(1, "0.5", "0.52")], START) is None
    assert kh.closing_probability([candle(0, "0.2", "0.8")], START) is None
    assert kh.closing_probability([candle(0, None, "0.52")], START) is None


def test_download_resumes_without_asking_again(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(kh, "fetch_markets", lambda series: [market("LA"), market("UTA")])
    def fetch(games):
        asked.extend(g.ticker for g in games)
        return {g.ticker: [candle(0, "0.5", "0.5200")] for g in games}
    monkeypatch.setattr(kh, "archive_cutoff", lambda: datetime(2026, 11, 14, tzinfo=timezone.utc))
    monkeypatch.setattr(kh, "fetch_recent", fetch)
    out = tmp_path / "k.csv"
    assert kh.download("KXNHLGAME", out) == 1
    assert kh.download("KXNHLGAME", out) == 0
    assert len(asked) == 1
    from betting.cli import load_closing
    [(key, odds)] = load_closing(out).items()
    assert key == ("2026-12-26", "LAK", "UTA") and odds[0] == pytest.approx(1 / 0.51, abs=1e-3)


def test_resuming_a_run_that_stopped_before_any_game_keeps_one_header(tmp_path, monkeypatch):
    monkeypatch.setattr(kh, "archive_cutoff", lambda: START)
    monkeypatch.setattr(kh, "fetch_markets", lambda series: [])
    out = tmp_path / "k.csv"
    kh.download("KXNHLGAME", out)
    kh.download("KXNHLGAME", out)
    assert out.read_text().count("home_odds") == 1


def test_recent_games_are_fetched_by_day_and_old_ones_from_the_archive(tmp_path, monkeypatch):
    old = "KXNHLGAME-25DEC26MTLBOS"
    archived = {**market("BOS", old), "expected_expiration_time": "2025-12-27T06:00:00Z"}
    monkeypatch.setattr(kh, "fetch_markets", lambda s: [
        archived, {**archived, "ticker": old + "-MTL"}, market("LA"), market("UTA"),
        market("SJ", "KXNHLGAME-26DEC26VGKSJ"), market("VGK", "KXNHLGAME-26DEC26VGKSJ")])
    monkeypatch.setattr(kh, "archive_cutoff", lambda: datetime(2026, 11, 14, tzinfo=timezone.utc))
    calls = []
    monkeypatch.setattr(kh, "fetch_recent", lambda gs: calls.append(len(gs)) or {})
    monkeypatch.setattr(kh, "fetch_archived", lambda g: calls.append(g.ticker) or [])
    kh.download("KXNHLGAME", tmp_path / "k.csv")
    assert calls == [2, old + "-BOS"]


def test_home_team_is_not_confused_when_codes_overlap():
    e = "KXNHLGAME-26DEC26LAFLA"
    [g] = kh.past_games([market("LA", e), market("FLA", e)])
    assert (g.home, g.away) == ("FLA", "LA")


def test_a_game_listed_twice_is_read_once():
    assert len(kh.past_games([market("LA"), market("UTA"), market("LA"), market("UTA")])) == 1

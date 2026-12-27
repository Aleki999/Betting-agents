import sqlite3
from datetime import datetime, timedelta, timezone
import pytest
from betting.models import Bet, Event, Quote
from betting.store import Store

T0 = datetime(2026, 12, 27, 20, tzinfo=timezone.utc)
START = T0 + timedelta(hours=4)
EV = Event("nhl:1", "nhl", START, "TOR", "MTL")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_event(EV)
    return s


def predict(s, now=T0, variant="A", p=0.5):
    s.add_prediction("nhl:1", variant, {"home": p, "away": 1 - p}, now)


def test_predictions_cannot_be_changed(store):
    predict(store)
    with pytest.raises(sqlite3.IntegrityError):
        predict(store, p=0.9)
    with pytest.raises(sqlite3.IntegrityError):
        store.db.execute("UPDATE predictions SET p=0.9")
    with pytest.raises(sqlite3.IntegrityError):
        store.db.execute("DELETE FROM predictions")


def test_prediction_refused_after_start(store):
    with pytest.raises(ValueError):
        predict(store, now=START)


def test_settle_win_and_bankroll(store):
    predict(store)
    store.add_bet(Bet("nhl:1", "home", "x", 2.5, 10, 0.5), "A", T0)
    store.settle("nhl:1", "home")
    assert store.bankroll("nhl", "A") == 1015
    store.settle("nhl:1", "home")  # settling again changes nothing
    assert store.bankroll("nhl", "A") == 1015


def test_settle_loss(store):
    store.add_bet(Bet("nhl:1", "away", "x", 2.5, 10, 0.5), "A", T0)
    store.settle("nhl:1", "home")
    assert store.bankroll("nhl", "A") == 990


def test_void_returns_stake(store):
    store.add_bet(Bet("nhl:1", "away", "x", 2.5, 10, 0.5), "A", T0)
    store.settle("nhl:1", "void")
    assert store.bankroll("nhl", "A") == 1000


def test_staked_on_counts_only_that_day(store):
    store.add_bet(Bet("nhl:1", "away", "x", 2.5, 10, 0.5), "A", T0)
    # 00:00 UTC on the 28th is still the evening of the 27th in Toronto
    assert store.staked_on("nhl", "A", START) == 10
    assert store.staked_on("nhl", "A", START + timedelta(days=1)) == 0


def test_closing_quotes_need_late_snapshot_after_pick(store):
    two = [Quote("x", "home", 2.0), Quote("x", "away", 2.0)]
    predict(store)
    store.add_quotes("nhl:1", two, T0)
    assert store.closing_quotes("nhl:1") == []
    late = START - timedelta(minutes=30)
    store.add_quotes("nhl:1", [Quote("x", "home", 1.8), Quote("x", "away", 2.2)], late)
    assert {q.odds for q in store.closing_quotes("nhl:1")} == {1.8, 2.2}
    store.add_quotes("nhl:1", two, START + timedelta(minutes=1))  # live odds ignored
    assert {q.odds for q in store.closing_quotes("nhl:1")} == {1.8, 2.2}


def test_closing_quotes_ignore_snapshot_the_pick_was_made_from(store):
    late = START - timedelta(minutes=30)
    store.add_quotes("nhl:1", [Quote("x", "home", 2.0)], late)
    predict(store, now=late)
    assert store.closing_quotes("nhl:1") == []


def test_unsettled_lists_started_events_only(store):
    predict(store)
    assert store.unsettled("nhl", T0) == []
    assert [e.id for e in store.unsettled("nhl", START + timedelta(hours=3))] == ["nhl:1"]
    store.settle("nhl:1", "home")
    assert store.unsettled("nhl", START + timedelta(hours=3)) == []


def test_postponed_game_keeps_its_original_start(store):
    from dataclasses import replace
    store.add_event(replace(EV, start=START + timedelta(hours=1)))
    assert store.closing_quotes("nhl:1") == []
    assert store.staked_on("nhl", "A", START) == 0
    store.add_event(replace(EV, start=START + timedelta(days=20)))
    predict(store)
    assert store.unsettled("nhl", START + timedelta(hours=2))[0].start == START + timedelta(hours=1)


def test_waits_for_another_job_that_is_writing(tmp_path):
    import sqlite3
    import threading
    s = Store(tmp_path / "t.db")
    other = sqlite3.connect(tmp_path / "t.db", check_same_thread=False, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    threading.Timer(6, lambda: other.execute("COMMIT")).start()
    s.add_event(Event("x:1", "x", datetime(2026, 1, 1, tzinfo=timezone.utc), "H", "A"))

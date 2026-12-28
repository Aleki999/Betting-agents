from datetime import datetime, timedelta, timezone
import pytest
from betting.books import book_table, value_now
from betting.models import Event, Quote
from betting.odds import devig
from betting.store import Store

T0 = datetime(2026, 12, 27, 17, tzinfo=timezone.utc)
START = T0 + timedelta(hours=5)


def two(book, home, away):
    return [Quote(book, "home", home), Quote(book, "away", away)]


FAIR = two("pinnacle", 1.95, 1.95) + two("kalshi", 1.96, 1.96)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_event(Event("nhl:1", "nhl", START, "Home", "Away"))
    return s


def test_book_is_scored_on_its_cut_and_value_against_sharp_prices(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 2.10, 1.80) + two("stingy", 1.80, 1.80), T0)
    t = book_table(store, "nhl", {"generous", "stingy"})
    assert set(t) == {"generous", "stingy"}
    assert t["stingy"].cut == pytest.approx(2 / 1.8 - 1)
    assert (t["generous"].games, t["generous"].value_bets, t["stingy"].value_bets) == (1, 1, 0)
    assert t["generous"].best_price_share == 1.0  # best on home, tied on away


def test_ordinary_books_do_not_set_the_fair_price(store):
    store.add_quotes("nhl:1", two("generous", 2.10, 1.80) + two("other", 1.9, 1.9), T0)
    assert book_table(store, "nhl", {"generous"}) == {}


def test_a_sharp_book_you_can_bet_at_is_not_judged_by_itself(store):
    store.add_quotes("nhl:1", two("pinnacle", 2.2, 1.75) + two("kalshi", 1.96, 1.96), T0)
    assert book_table(store, "nhl", {"pinnacle"})["pinnacle"].value_bets == 1


def test_value_bet_is_graded_once_from_the_first_snapshot(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 2.10, 1.80), T0)
    store.add_quotes("nhl:1", FAIR + two("generous", 2.30, 1.65), T0 + timedelta(hours=1))
    closing = two("pinnacle", 1.80, 2.10) + two("generous", 1.8, 2.0)
    store.add_quotes("nhl:1", closing, START - timedelta(minutes=20))
    store.settle("nhl:1", "home")
    r = book_table(store, "nhl", {"generous"})["generous"]
    assert r.value_bets == 1 and r.returns == [pytest.approx(1.10)]
    assert r.clv == [pytest.approx(2.10 * devig({"home": 1.80, "away": 2.10})["home"] - 1)]  # fair close from sharp books only


def test_later_snapshot_counts_when_value_appears_later(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 1.9, 1.9), T0)
    store.add_quotes("nhl:1", FAIR + two("generous", 2.10, 1.80), T0 + timedelta(hours=1))
    assert book_table(store, "nhl", {"generous"})["generous"].value_bets == 1


def test_live_prices_after_the_start_are_ignored(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 9.0, 1.05), START + timedelta(minutes=5))
    assert book_table(store, "nhl", {"generous"}) == {}


def test_value_now_lists_only_bettable_value_best_first(store):
    quotes = {"nhl:1": FAIR + two("generous", 2.10, 1.80) + two("better", 2.15, 1.7) + two("foreign", 3.0, 1.3)}
    ev = Event("nhl:1", "nhl", START, "Home", "Away")
    found = value_now([ev], quotes, {"generous", "better"})
    assert [(v.book, v.team) for v in found] == [("better", "Home"), ("generous", "Home")]
    assert found[0].value == pytest.approx(0.075)


def test_value_first_seen_at_the_close_is_not_graded_against_itself(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 1.9, 1.9), T0)
    store.add_quotes("nhl:1", FAIR + two("generous", 2.10, 1.80), START - timedelta(minutes=20))
    r = book_table(store, "nhl", {"generous"})["generous"]
    assert r.value_bets == 1 and r.clv == []


def test_prices_hours_before_the_start_are_not_a_closing_price(store):
    store.add_quotes("nhl:1", FAIR + two("generous", 2.10, 1.80), T0)
    store.add_quotes("nhl:1", FAIR + two("generous", 1.9, 1.9), T0 + timedelta(hours=1))
    assert book_table(store, "nhl", {"generous"})["generous"].clv == []


def test_snapshot_follows_games_that_were_only_compared(store):
    from betting.pipeline import run_snapshot
    ev = Event("nhl:1", "nhl", START, "Home", "Away")

    class Agent:
        key = "nhl"
        def upcoming(self, now, until): return [ev]
        def quotes(self, events, paid=True): return {"nhl:1": FAIR}, []
    store.add_quotes("nhl:1", FAIR, T0)
    run_snapshot(Agent(), store, START - timedelta(minutes=20), timedelta(minutes=45))
    assert len(store.pregame_snapshots("nhl")[0][3]) == 2

from datetime import datetime, timedelta, timezone
import pytest
from betting.models import Event, Quote
from betting.pipeline import run_picks, run_settle, run_snapshot
from betting.research import Forecast
from betting.sheet import render
from betting.store import Store

NOW = datetime(2026, 12, 27, 17, tzinfo=timezone.utc)


def event(i, hours):
    return Event(f"nhl:{i}", "nhl", NOW + timedelta(hours=hours), f"Home{i}", f"Away{i}")


class FakeAgent:
    key = "nhl"

    def __init__(self, events, quotes=None, results=None, warnings=()):
        self.events, self._quotes, self.results = events, quotes, results or {}
        self.warnings, self.quote_calls = list(warnings), 0

    def upcoming(self, now, until):
        return [e for e in self.events if now < e.start <= until]

    def quotes(self, events, paid=True):
        self.quote_calls += 1
        q = [Quote("kalshi", "home", 2.0), Quote("kalshi", "away", 2.0),
             Quote("betmgm_ca_on", "home", 2.3), Quote("betmgm_ca_on", "away", 1.7)]
        return {e.id: q if self._quotes is None else self._quotes for e in events}, self.warnings

    def stats(self, e):
        return {"home": 0.6, "away": 0.4}

    def context(self, e):
        return "form"

    def assumptions(self, e):
        return "expected starters: X, Y"

    def result(self, e, now):
        return self.results.get(e.id)


class FakeResearch:
    def __init__(self, fail=()):
        self.fail = fail

    def forecast(self, event, base, context):
        if event.id in self.fail:
            raise ValueError("research stopped early: refusal")
        return Forecast({"home": base["home"] + 0.02, "away": base["away"] - 0.02}, "goalie out")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def variants(store, eid):
    return {r[0] for r in store.db.execute("SELECT DISTINCT variant FROM predictions WHERE event_id=?", (eid,))}


def picks(agent, store, research=None, now=NOW):
    return run_picks(agent, store, research, now, timedelta(hours=12), bettable={"betmgm_ca_on"})


def test_all_versions_logged_and_bet(store):
    assert picks(FakeAgent([event(1, 3)]), store, FakeResearch()) == []
    assert variants(store, "nhl:1") == {"A", "B", "C"}
    rows = store.db.execute("SELECT variant, book, odds FROM bets ORDER BY variant").fetchall()
    assert ("B", "betmgm_ca_on", 2.3) in [tuple(r) for r in rows]


def test_started_and_distant_games_get_no_prediction(store):
    picks(FakeAgent([event(1, -1), event(2, 30)]), store)
    assert store.db.execute("SELECT COUNT(*) FROM predictions").fetchone()[0] == 0


def test_running_twice_changes_nothing_and_spends_no_odds_credits(store):
    a = FakeAgent([event(1, 3)])
    picks(a, store)
    before = [tuple(r) for r in store.db.execute("SELECT * FROM predictions")]
    picks(a, store, now=NOW + timedelta(hours=1))
    assert [tuple(r) for r in store.db.execute("SELECT * FROM predictions")] == before
    assert a.quote_calls == 1


def test_research_failure_keeps_other_versions_and_is_reported(store):
    w = picks(FakeAgent([event(1, 3), event(2, 3)]), store, FakeResearch(fail={"nhl:1"}))
    assert variants(store, "nhl:1") == {"A", "B"} and variants(store, "nhl:2") == {"A", "B", "C"}
    assert any("refusal" in x for x in w)


def test_no_prices_means_no_locked_prediction(store):
    w = picks(FakeAgent([event(1, 3)], quotes=[], warnings=["kalshi: down"]), store)
    assert variants(store, "nhl:1") == set()
    assert "kalshi: down" in w and any("no prices" in x for x in w)


def test_daily_limit_holds_across_runs(store):
    for i in range(10):
        picks(FakeAgent([event(i, 3)]), store)
    assert store.staked_on("nhl", "B", NOW + timedelta(hours=3)) <= 50


def test_snapshot_only_for_predicted_games_about_to_start(store):
    a = FakeAgent([event(1, 3), event(2, 8)])
    picks(a, store)
    assert run_snapshot(a, store, NOW + timedelta(hours=2, minutes=30), timedelta(minutes=45)) == []
    assert store.closing_quotes("nhl:1") and not store.closing_quotes("nhl:2")
    calls = a.quote_calls
    run_snapshot(a, store, NOW + timedelta(hours=5), timedelta(minutes=45))
    assert a.quote_calls == calls


def test_settle_records_results_and_leaves_open_games(store):
    a = FakeAgent([event(1, 3), event(2, 3)], results={"nhl:1": "home"})
    picks(a, store)
    assert run_settle(a, store, NOW + timedelta(hours=8)) == 1
    assert store.bankroll("nhl", "B") > 1000
    assert [e.id for e in store.unsettled("nhl", NOW + timedelta(hours=8))] == ["nhl:2"]


def test_sheet_shows_what_to_bet_and_minimum_odds(store):
    picks(FakeAgent([event(1, 3)]), store, FakeResearch())
    text = render(store, "nhl", NOW, NOW + timedelta(hours=12), {"betmgm_ca_on"})
    assert "Away1 at Home1" in text and "BET" in text and "betmgm_ca_on" in text
    assert "goalie out" in text and "expected starters: X, Y" in text


def test_sheet_marks_prices_you_cannot_bet(store):
    q = [Quote("kalshi", "home", 2.6), Quote("kalshi", "away", 1.6)]
    picks(FakeAgent([event(1, 3)], quotes=q), store)
    text = render(store, "nhl", NOW, NOW + timedelta(hours=12), {"betmgm_ca_on"})
    assert "kalshi*" in text and "not available to you" in text


def test_sheet_gives_minimum_odds_for_both_sides(store):
    q = [Quote("betmgm_ca_on", "home", 1.9), Quote("betmgm_ca_on", "away", 1.9)]
    picks(FakeAgent([event(1, 3)], quotes=q), store)
    text = render(store, "nhl", NOW, NOW + timedelta(hours=12), {"betmgm_ca_on"})
    assert "| A | 50.0%, bet at 2.06+ | 50.0%, bet at 2.06+ |" in text

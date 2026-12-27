from datetime import datetime, timedelta, timezone
import math, random
import pytest
from betting.models import Bet, Event, Quote
from betting.scoring import scoreboard
from betting.store import Store

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def fill(s, n, p_a, p_b, seed=1, bets=False, close=2.0):
    rng = random.Random(seed)
    for i in range(n):
        eid, start = f"nhl:{i}", T0 + timedelta(days=i, hours=5)
        s.add_event(Event(eid, "nhl", start, "TOR", "MTL"))
        now = start - timedelta(hours=4)
        s.add_prediction(eid, "A", {"home": p_a, "away": 1 - p_a}, now)
        s.add_prediction(eid, "B", {"home": p_b, "away": 1 - p_b}, now)
        if bets:
            s.add_bet(Bet(eid, "home", "x", 2.2, 10, p_b), "B", now)
            qs = [Quote(b, o, close) for b in "xy" for o in ("home", "away")]
            s.add_quotes(eid, qs, start - timedelta(minutes=10))
        s.settle(eid, "home" if rng.random() < 0.7 else "away")


def test_log_loss_and_paired_gain(tmp_path):
    s = Store(tmp_path / "t.db")
    fill(s, 400, 0.5, 0.7)
    r = scoreboard(s, "nhl")
    assert r["A"].log_loss == pytest.approx(math.log(2))
    assert r["B"].log_loss < r["A"].log_loss
    lo, mean, hi = r["B"].gain_vs_previous
    assert 0 < lo < mean < hi


def test_checkpoint_passes_only_with_enough_bets_and_clv(tmp_path):
    s = Store(tmp_path / "t.db")
    fill(s, 400, 0.5, 0.7)
    assert scoreboard(s, "nhl")["B"].verdict == "not enough data"
    s2 = Store(tmp_path / "u.db")
    fill(s2, 400, 0.5, 0.7, bets=True)
    b = scoreboard(s2, "nhl")["B"]
    assert b.clv[1] == pytest.approx(0.10)  # took 2.2, fair closing odds 2.0
    assert b.verdict == "PASS"


def test_checkpoint_fails_when_model_is_worse(tmp_path):
    s = Store(tmp_path / "t.db")
    fill(s, 400, 0.7, 0.4, bets=True)
    assert scoreboard(s, "nhl")["B"].verdict == "no edge shown"


def test_void_games_are_not_graded(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_event(Event("nhl:1", "nhl", T0 + timedelta(hours=5), "TOR", "MTL"))
    s.add_prediction("nhl:1", "A", {"home": 0.5, "away": 0.5}, T0)
    s.settle("nhl:1", "void")
    assert scoreboard(s, "nhl")["A"].games == 0


def test_versions_compared_on_shared_games_only(tmp_path):
    s = Store(tmp_path / "t.db")
    fill(s, 20, 0.5, 0.7)
    s.add_event(Event("nhl:x", "nhl", T0 + timedelta(hours=5), "TOR", "MTL"))
    s.add_prediction("nhl:x", "A", {"home": 0.01, "away": 0.99}, T0)
    s.settle("nhl:x", "home")
    r = scoreboard(s, "nhl")
    assert r["A"].games == 21 and r["B"].shared_with_previous == 20

import json
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
import pytest
from betting.models import Event
from betting.research import MAX_SHIFT, RESERVE, Budget, Researcher, cost

EV = Event("nhl:1", "nhl", datetime(2026, 12, 28, tzinfo=timezone.utc), "Toronto Maple Leafs", "Montreal Canadiens")
BASE = {"home": 0.5, "away": 0.5}
DAY = date(2026, 12, 28)


def reply(probs, stop="end_turn"):
    body = {"probabilities": [{"outcome": k, "p": v} for k, v in probs.items()],
            "reason": "Starter confirmed out", "sources": ["https://example.com"]}
    return NS(stop_reason=stop, container=None, content=[NS(type="text", text=json.dumps(body))])


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.beta = NS(messages=self)

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def run(*replies):
    c = FakeClient(*replies)
    return Researcher(c).forecast(EV, BASE, "recent form"), c


def test_small_adjustment_is_kept_with_reason():
    f, _ = run(reply({"home": 0.55, "away": 0.45}))
    assert f.probs["home"] == pytest.approx(0.55)
    assert "Starter confirmed out" in f.note and "example.com" in f.note


def test_extreme_answer_is_capped():
    f, _ = run(reply({"home": 0.99, "away": 0.01}))
    assert f.probs["home"] < 0.61 and MAX_SHIFT == 0.4


@pytest.mark.parametrize("probs", [{"home": 0.5}, {"home": 0.9, "away": 0.9}, {"home": 1.2, "away": -0.2}])
def test_nonsense_probabilities_are_rejected(probs):
    with pytest.raises(ValueError):
        run(reply(probs))


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_unfinished_answers_are_rejected(stop):
    with pytest.raises(ValueError, match=stop):
        run(reply(BASE, stop))


def test_paused_turn_is_resumed():
    paused = NS(stop_reason="pause_turn", container=NS(id="c1"), content=[NS(type="server_tool_use")])
    f, c = run(paused, reply({"home": 0.52, "away": 0.48}))
    assert f.probs["home"] == pytest.approx(0.52)
    assert c.calls[1]["container"] == "c1"
    assert c.calls[1]["messages"][-1]["role"] == "assistant"


# cost and daily limit
def usage(inp=0, out=0, read=0, write=0, searches=0, iterations=None):
    return NS(input_tokens=inp, output_tokens=out, cache_read_input_tokens=read, cache_creation_input_tokens=write,
              server_tool_use=NS(web_search_requests=searches), iterations=iterations)


def test_cost_counts_tokens_and_searches():
    assert cost(usage(inp=100_000, out=2_000, searches=3)) == pytest.approx(0.40 + 0.04 + 0.03)
    assert cost(usage(read=1_000_000, write=100_000)) == pytest.approx(0.20 + 0.50)


def test_cost_includes_a_declined_first_model():
    parts = [NS(type="message", input_tokens=100_000, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0),
             NS(type="fallback_message", input_tokens=100_000, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)]
    assert cost(usage(inp=100_000, iterations=parts)) > 0.8


def paid(r, **kw):
    r.usage = usage(**kw)
    return r


def test_spending_is_recorded_even_when_the_answer_is_unusable(tmp_path):
    b = Budget(tmp_path / "t.db", 2.0, DAY)
    c = FakeClient(paid(reply(BASE, "refusal"), inp=50_000), paid(reply(BASE), inp=100_000))
    r = Researcher(c, b)
    with pytest.raises(ValueError):
        r.forecast(EV, BASE, "")
    r.forecast(EV, BASE, "")
    assert b.spent() == pytest.approx(0.6)
    assert Budget(tmp_path / "t.db", 2.0, DAY).spent() == pytest.approx(0.6)  # survives a restart
    assert Budget(tmp_path / "t.db", 2.0, date(2026, 12, 29)).spent() == 0     # new day


def test_nothing_is_asked_once_the_daily_limit_could_be_passed(tmp_path):
    b = Budget(tmp_path / "t.db", 1.0, DAY)
    c = FakeClient(paid(reply(BASE), inp=200_000), paid(reply(BASE)))
    r = Researcher(c, b)
    r.forecast(EV, BASE, "")
    with pytest.raises(ValueError, match="daily limit"):
        r.forecast(EV, BASE, "")
    assert len(c.calls) == 1


def test_a_timeout_counts_because_it_may_still_be_billed(tmp_path):
    import anthropic, httpx2
    b = Budget(tmp_path / "t.db", 2.0, DAY)
    with pytest.raises(anthropic.APITimeoutError):
        Researcher(FakeClient(anthropic.APITimeoutError(httpx2.Request("POST", "https://x"))), b).forecast(EV, BASE, "")
    assert b.spent() == RESERVE


def test_parallel_games_cannot_pass_the_limit_together(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    b = Budget(tmp_path / "t.db", 1.0, DAY)
    c = FakeClient(*[paid(reply(BASE), inp=100_000) for _ in range(8)])
    r = Researcher(c, b)

    def go(_):
        try:
            r.forecast(EV, BASE, "")
        except ValueError:
            pass
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(go, range(8)))
    assert b.spent() <= 1.0 and len(c.calls) == 2

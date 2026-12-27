import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS
import pytest
from betting.models import Event
from betting.research import MAX_SHIFT, Researcher

EV = Event("nhl:1", "nhl", datetime(2026, 12, 28, tzinfo=timezone.utc), "Toronto Maple Leafs", "Montreal Canadiens")
BASE = {"home": 0.5, "away": 0.5}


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

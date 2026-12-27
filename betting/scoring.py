"""Grades each version: did more analysis make better predictions?"""
import math
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .odds import consensus
from .store import Store

VARIANTS = ("A", "B", "C")
MIN_GAMES = 300
MIN_BETS = 100
Interval = tuple[float, float, float]  # low, mean, high (95%)


@dataclass
class Score:
    games: int = 0
    log_loss: float | None = None
    brier: float | None = None
    shared_with_previous: int = 0
    gain_vs_previous: Interval | None = None  # log-loss improvement
    gain_vs_a: Interval | None = None
    bets: int = 0
    staked: float = 0.0
    profit: float = 0.0
    roi: Interval | None = None
    clv_bets: int = 0
    clv: Interval | None = None
    verdict: str = "not enough data"


def interval(xs: list[float]) -> Interval | None:
    if len(xs) < 2:
        return None
    a = np.asarray(xs)
    half = 1.96 * a.std(ddof=1) / math.sqrt(len(a))
    return float(a.mean() - half), float(a.mean()), float(a.mean() + half)


def _gain(better: dict[str, float], base: dict[str, float]) -> list[float]:
    return [base[e] - better[e] for e in better.keys() & base.keys()]


def _verdict(variant: str, s: Score, games_vs_a: int) -> str:
    games = s.games if variant == "A" else games_vs_a
    if games < MIN_GAMES or s.clv_bets < MIN_BETS:
        return "not enough data"
    sharper = variant == "A" or (s.gain_vs_a is not None and s.gain_vs_a[0] > 0)
    return "PASS" if sharper and s.clv and s.clv[0] > 0 else "no edge shown"


def scoreboard(store: Store, agent: str) -> dict[str, Score]:
    results = {r["id"]: r["result"] for r in store.db.execute(
        "SELECT id, result FROM events WHERE agent=? AND result IS NOT NULL AND result!='void'",
        (agent,))}
    probs: dict[str, dict[str, dict[str, float]]] = {v: defaultdict(dict) for v in VARIANTS}
    for r in store.db.execute("SELECT event_id, variant, outcome, p FROM predictions"):
        if r["event_id"] in results:
            probs[r["variant"]][r["event_id"]][r["outcome"]] = r["p"]

    losses = {v: {e: -math.log(max(p[results[e]], 1e-9)) for e, p in probs[v].items()}
              for v in VARIANTS}
    out = {}
    for i, v in enumerate(VARIANTS):
        s = Score(games=len(losses[v]))
        if s.games:
            s.log_loss = float(np.mean(list(losses[v].values())))
            s.brier = float(np.mean([sum((q - (o == results[e])) ** 2 for o, q in p.items())
                                     for e, p in probs[v].items()]))
        vs_a: list[float] = []
        if i:
            shared = _gain(losses[v], losses[VARIANTS[i - 1]])
            s.shared_with_previous, s.gain_vs_previous = len(shared), interval(shared)
            vs_a = _gain(losses[v], losses["A"])
            s.gain_vs_a = interval(vs_a)

        returns, clvs = [], []
        for b in store.db.execute(
                "SELECT b.* FROM bets b JOIN events ON id=event_id "
                "WHERE agent=? AND variant=? AND result IS NOT NULL AND result!='void'", (agent, v)):
            s.staked += b["stake"]
            s.profit += b["profit"]
            returns.append(b["profit"] / b["stake"])
            close = consensus(store.closing_quotes(b["event_id"]))
            if close:
                clvs.append(b["odds"] * close[b["outcome"]] - 1)
        s.bets, s.roi = len(returns), interval(returns)
        s.clv_bets, s.clv = len(clvs), interval(clvs)
        s.verdict = _verdict(v, s, len(vs_a))
        out[v] = s
    return out

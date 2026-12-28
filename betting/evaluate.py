"""Compares a model's past forecasts with market prices. Shared by every sport's backtest."""
import math
from dataclasses import dataclass, field

import numpy as np

from .models import Probs
from .odds import pool
from .scoring import Interval, interval

WEIGHTS = (0.0, 0.25, 0.5, 0.7, 0.85, 1.0)  # market shares tried


@dataclass
class ModelTest:
    games: int
    base_log_loss: float
    stats_log_loss: float
    predictions: list[Probs]
    market_games: int = 0
    market_log_loss: float | None = None
    pooled_log_loss: dict[float, float] = field(default_factory=dict)  # by market share
    gain_vs_market: dict[float, Interval] = field(default_factory=dict)


def _loss(probs: list[Probs], results: list[str]) -> list[float]:
    return [-math.log(p[r]) for p, r in zip(probs, results)]


def evaluate(base: list[Probs], stats: list[Probs], market: list[Probs | None],
             results: list[str]) -> ModelTest:
    """One entry per game in every list; `market` is None where no price is known."""
    if not results:
        raise ValueError("Not enough past games to test on. Run: betting backfill")
    out = ModelTest(len(results), float(np.mean(_loss(base, results))),
                    float(np.mean(_loss(stats, results))), stats)
    priced = [(p, m, r) for p, m, r in zip(stats, market, results) if m]
    if len(priced) > 1:
        won = [r for _, _, r in priced]
        reference = _loss([m for _, m, _ in priced], won)
        out.market_games, out.market_log_loss = len(priced), float(np.mean(reference))
        for w in WEIGHTS:
            pooled = _loss([pool(m, p, w) for p, m, _ in priced], won)
            out.pooled_log_loss[w] = float(np.mean(pooled))
            out.gain_vs_market[w] = interval([a - b for a, b in zip(reference, pooled)])
    return out

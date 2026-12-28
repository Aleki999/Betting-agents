"""Esports model: a skill rating per team, learned from maps won and lost.

It knows nothing about roster changes, map picks or drafts.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import numpy as np

from .evaluate import ModelTest, evaluate
from .models import Probs

# Starting rating by tournament tier (1 is the top), unknown in the middle.
START = {1: 1700.0, 2: 1620.0, 3: 1560.0, 4: 1500.0, 5: 1440.0, None: 1500.0}
K_BASE, K_NEW, NEW_MATCHES = 16.0, 48.0, 8.0  # points per map; new teams move faster
CONFIDENT = 10.0             # matches until a rating counts half
DELAY = timedelta(hours=12)  # picks are made hours ahead, so newer results are not known yet
MIN_FIT = 300                # past matches needed to calibrate
L2 = 5.0


@dataclass(frozen=True)
class Match:
    game: str
    id: str
    start: datetime
    home: str  # team id
    away: str
    home_name: str
    away_name: str
    best_of: int
    home_maps: int
    away_maps: int
    tier: int | None
    league: str
    token: str | None = None    # Polymarket's id for the first team's price
    close: float | None = None  # market chance of the first team before the start

    @property
    def home_won(self) -> bool:
        return self.home_maps > self.away_maps


def series(p: float, best_of: int) -> float:
    """Chance to win a best-of-N when each map is won with chance p."""
    need = best_of // 2 + 1
    return sum(math.comb(need - 1 + lost, lost) * p ** need * (1 - p) ** lost for lost in range(need))


class Ratings:
    def __init__(self):
        self.rating: dict[str, float] = {}
        self.played: dict[str, int] = defaultdict(int)

    def get(self, team: str, tier: int | None) -> float:
        return self.rating.get(team, START.get(tier, START[None]))

    def features(self, home: str, away: str, tier: int | None, best_of: int) -> list[float]:
        """Log-odds from the rating gap, and the same scaled by how well both teams are known."""
        gap = self.get(home, tier) - self.get(away, tier)
        p = min(max(series(1 / (1 + 10 ** (-gap / 400)), best_of), 1e-4), 1 - 1e-4)
        z = math.log(p / (1 - p))
        n = min(self.played.get(home, 0), self.played.get(away, 0))
        return [z, z * n / (n + CONFIDENT)]

    def update(self, m: Match) -> None:
        home, away = self.get(m.home, m.tier), self.get(m.away, m.tier)
        expected = 1 / (1 + 10 ** ((away - home) / 400))
        surprise = m.home_maps - (m.home_maps + m.away_maps) * expected
        for team, now, sign in ((m.home, home, 1), (m.away, away, -1)):
            k = K_BASE + K_NEW * math.exp(-self.played[team] / NEW_MATCHES)
            self.rating[team] = now + sign * k * surprise
            self.played[team] += 1


def _fit(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Logistic fit without an intercept, so swapping the teams swaps the forecast."""
    w = np.array([0.5, 0.5])
    prior = w.copy()
    if len(y) < MIN_FIT:
        return prior
    for _ in range(25):
        p = 1 / (1 + np.exp(-x @ w))
        step = np.linalg.solve(x.T @ (x * (p * (1 - p))[:, None]) + L2 * np.eye(2),
                               x.T @ (p - y) + L2 * (w - prior))
        w = w - step
        if np.abs(step).max() < 1e-8:
            break
    return w


def _probs(w: np.ndarray, f: list[float]) -> Probs:
    p = min(max(1 / (1 + math.exp(-float(w @ np.array(f)))), 1e-4), 1 - 1e-4)
    return {"home": p, "away": 1 - p}


def _walk(matches: list[Match]) -> tuple[list[Match], np.ndarray, Ratings]:
    """Features of every match from results known DELAY before it, and the final ratings."""
    ordered = sorted(matches, key=lambda m: (m.start, m.id))
    ratings, rows, done = Ratings(), [], 0
    for m in ordered:
        while ordered[done].start <= m.start - DELAY:
            ratings.update(ordered[done])
            done += 1
        rows.append(ratings.features(m.home, m.away, m.tier, m.best_of))
    for m in ordered[done:]:
        ratings.update(m)
    return ordered, np.array(rows, float).reshape(-1, 2), ratings


@dataclass
class EsportsModel:
    weights: np.ndarray
    ratings: Ratings

    def predict(self, home: str, away: str, tier: int | None, best_of: int) -> Probs:
        return _probs(self.weights, self.ratings.features(home, away, tier, best_of))


def train(matches: list[Match]) -> EsportsModel:
    ordered, x, ratings = _walk(matches)
    return EsportsModel(_fit(x, np.array([m.home_won for m in ordered], float)), ratings)


def backtest(matches: list[Match]) -> ModelTest:
    """Predict month by month, calibrated on earlier months only."""
    ordered, x, _ = _walk(matches)
    y = np.array([m.home_won for m in ordered], float)
    month = np.array([m.start.year * 12 + m.start.month for m in ordered])
    stats, market, results = [], [], []
    for now in sorted(set(month)):
        before = month < now
        if before.sum() < MIN_FIT:
            continue
        w = _fit(x[before], y[before])
        for i in np.where(month == now)[0]:
            m = ordered[i]
            stats.append(_probs(w, x[i]))
            market.append({"home": m.close, "away": 1 - m.close} if m.close else None)
            results.append("home" if m.home_won else "away")
    return evaluate([{"home": 0.5, "away": 0.5}] * len(results), stats, market, results)


def merge_ids(matches: list[Match], names: dict[str, str]) -> list[Match]:
    """Give matches stored under a plain name the permanent id later seen for it."""
    return [replace(m, home=names.get(m.home, m.home), away=names.get(m.away, m.away)) for m in matches]

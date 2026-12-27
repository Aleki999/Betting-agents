"""NHL win-probability model built only from games played before the one predicted."""
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from .models import Probs
from .nhl_players import Lineup, PlayerTracker
from .nhl_types import Game
from .odds import devig, pool
from .scoring import Interval, interval

WINDOW = 20          # games of recent form
ELO_K = 6.0
ELO_HOME = 35.0
SEASON_CARRY = 0.7   # share of last season's rating kept
MIN_TRAIN = 500
POOL_WEIGHTS = (0.0, 0.25, 0.5, 0.7, 0.85, 1.0)  # market share of the pool


Lineups = dict[int, tuple[Lineup, Lineup]]  # game id -> home, away


@dataclass
class _Team:
    elo: float = 0.0
    season: int | None = None
    last_played: date | None = None
    goals: deque = field(default_factory=lambda: deque(maxlen=WINDOW))
    shots: deque = field(default_factory=lambda: deque(maxlen=WINDOW))


def _form(xs: deque) -> float:
    return sum(xs) / WINDOW  # short histories shrink towards zero


class Tracker:
    """Running team state. Call `features` before `update` for each game."""

    def __init__(self):
        self.teams: dict[str, _Team] = defaultdict(_Team)

    def _elo(self, t: _Team, season: int) -> float:
        return t.elo * SEASON_CARRY if t.season not in (None, season) else t.elo

    def features(self, home: str, away: str, day: date, season: int) -> dict[str, float]:
        h, a = self.teams.get(home, _Team()), self.teams.get(away, _Team())

        def b2b(t: _Team) -> int:
            return int(t.last_played is not None and (day - t.last_played).days == 1)
        return {
            "elo": self._elo(h, season) - self._elo(a, season),
            "goals": _form(h.goals) - _form(a.goals),
            "shots": _form(h.shots) - _form(a.shots),
            "home_b2b": b2b(h),
            "away_b2b": b2b(a),
        }

    def update(self, g: Game) -> None:
        h, a = self.teams[g.home], self.teams[g.away]
        for t in (h, a):
            t.elo = self._elo(t, g.season)
            if t.season not in (None, g.season):
                t.goals.clear()
                t.shots.clear()
            t.season, t.last_played = g.season, g.date
        expected = 1 / (1 + 10 ** (-(h.elo - a.elo + ELO_HOME) / 400))
        margin = abs(g.home_goals - g.away_goals)
        change = ELO_K * math.log(1 + margin) / math.log(2) * (g.home_won - expected)
        h.elo += change
        a.elo -= change
        h.goals.append(g.home_goals - g.away_goals)
        a.goals.append(g.away_goals - g.home_goals)
        h.shots.append(g.home_shots - g.away_shots)
        a.shots.append(g.away_shots - g.home_shots)


@dataclass
class Logistic:
    mean: np.ndarray
    scale: np.ndarray
    coef: np.ndarray  # intercept first

    @classmethod
    def fit(cls, x: np.ndarray, y: np.ndarray, l2: float = 5.0) -> "Logistic":
        mean, scale = x.mean(0), x.std(0)
        scale[scale == 0] = 1
        z = np.column_stack([np.ones(len(x)), (x - mean) / scale])
        penalty = np.diag([0.0] + [l2] * x.shape[1])
        w = np.zeros(z.shape[1])
        for _ in range(25):  # Newton's method
            p = 1 / (1 + np.exp(-z @ w))
            grad = z.T @ (p - y) + penalty @ w
            step = np.linalg.solve(z.T @ (z * (p * (1 - p))[:, None]) + penalty, grad)
            w -= step
            if abs(step).max() < 1e-8:
                break
        return cls(mean, scale, w)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        z = (np.atleast_2d(x) - self.mean) / self.scale
        return 1 / (1 + np.exp(-(self.coef[0] + z @ self.coef[1:])))


class State:
    """Team form and player ratings together, updated game by game."""

    def __init__(self):
        self.teams, self.players = Tracker(), PlayerTracker()

    def features(self, home: str, away: str, day: date, season: int,
                 known: tuple[Lineup, Lineup] | None = None) -> dict[str, float]:
        """Uses `known` lineups when given, otherwise the ones to expect that morning."""
        lines = known or (self.players.expected(home, day), self.players.expected(away, day))
        return self.teams.features(home, away, day, season) | self.players.features(*lines)

    def update(self, g: Game, lines: tuple[Lineup, Lineup] | None) -> None:
        self.teams.update(g)
        if lines:
            self.players.update(g, *lines)


def _dataset(games: list[Game], lineups: Lineups | None = None,
             mode: str = "expected") -> tuple[np.ndarray, np.ndarray, State]:
    state, rows, lineups = State(), [], lineups or {}
    for g in games:
        lines = lineups.get(g.id)
        f = state.features(g.home, g.away, g.date, g.season, lines if mode == "known" else None)
        rows.append(list(f.values()))
        state.update(g, lines)
    return np.array(rows, float), np.array([g.home_won for g in games], float), state


def _ordered(games: list[Game]) -> list[Game]:
    return sorted(games, key=lambda g: (g.date, g.id))


@dataclass
class NHLModel:
    logistic: Logistic
    state: State

    def predict(self, home: str, away: str, day: date, season: int) -> Probs:
        f = self.state.features(home, away, day, season)
        p = float(self.logistic(np.array(list(f.values()), float))[0])
        return {"home": p, "away": 1 - p}


def train(games: list[Game], lineups: Lineups | None = None) -> NHLModel:
    if len(games) < MIN_TRAIN:
        raise ValueError(f"only {len(games)} past games stored, need {MIN_TRAIN}: run backfill")
    x, y, state = _dataset(_ordered(games), lineups)
    return NHLModel(Logistic.fit(x, y), state)


@dataclass
class Backtest:
    games: int
    stats_log_loss: float
    home_rate_log_loss: float
    calibration: list[tuple[float, float, int]]  # predicted, actual, games
    market_games: int = 0
    market_log_loss: float | None = None
    stats_log_loss_on_market_games: float | None = None
    pooled_log_loss: dict[float, float] = field(default_factory=dict)
    gain_vs_market: dict[float, Interval] = field(default_factory=dict)  # 95% range, per market share


def _loss(p: np.ndarray, y: np.ndarray) -> float:
    return float(-np.mean(np.log(np.where(y == 1, p, 1 - p))))


def backtest(games: list[Game],
             closing: dict[tuple[str, str, str], tuple[float, float]] | None = None,
             lineups: Lineups | None = None, mode: str = "expected") -> Backtest:
    """Predict each season with a model fitted only on the seasons before it.

    `closing` maps (date, home, away) to decimal (home, away) odds.
    `mode` is "expected" (lineups guessed that morning) or "known" (confirmed before the game).
    """
    games = _ordered(games)
    x, y, _ = _dataset(games, lineups, mode)
    seasons = np.array([g.season for g in games])
    p, base, tested = np.zeros(len(games)), np.zeros(len(games)), np.zeros(len(games), bool)
    for s in sorted(set(seasons)):
        before, now = seasons < s, seasons == s
        if before.sum() < MIN_TRAIN:
            continue
        p[now], base[now], tested[now] = Logistic.fit(x[before], y[before])(x[now]), y[before].mean(), True
    if not tested.any():
        raise ValueError("need at least two seasons of games: run backfill")

    bins = np.minimum((p * 10).astype(int), 9)
    out = Backtest(
        games=int(tested.sum()),
        stats_log_loss=_loss(p[tested], y[tested]),
        home_rate_log_loss=_loss(base[tested], y[tested]),
        calibration=[(float(p[m].mean()), float(y[m].mean()), int(m.sum()))
                     for b in range(10) if (m := tested & (bins == b)).any()])

    rows = [(i, closing[k]) for i, g in enumerate(games)
            if tested[i] and closing and (k := (g.date.isoformat(), g.home, g.away)) in closing]
    if rows:
        idx = [i for i, _ in rows]
        market = [devig({"home": h, "away": a}) for _, (h, a) in rows]
        out.market_games = len(rows)
        out.market_log_loss = _loss(np.array([m["home"] for m in market]), y[idx])
        out.stats_log_loss_on_market_games = _loss(p[idx], y[idx])
        for w in POOL_WEIGHTS:
            pooled = [pool(m, {"home": q, "away": 1 - q}, w)["home"] for m, q in zip(market, p[idx])]
            out.pooled_log_loss[w] = _loss(np.array(pooled), y[idx])
            gains = [math.log(q if won else 1 - q) - math.log(m["home"] if won else 1 - m["home"])
                     for q, m, won in zip(pooled, market, y[idx])]
            if len(gains) > 1:
                out.gain_vs_market[w] = interval(gains)
    return out

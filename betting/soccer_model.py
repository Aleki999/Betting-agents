"""Soccer model: attack and defence ratings from goals and shots on target.

Each league is fitted on its own, recent matches count most, and only matches
before the day being predicted are used.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from .models import Probs
from .odds import devig, pool
from .scoring import Interval, interval

OUTCOMES = ("home", "draw", "away")
HALF_LIFE = 365.0       # days until a match counts half
WINDOW = 3 * 365        # days of matches used
SHOT_SHARE = 0.5        # part of a team's "goals" taken from shots on target, which are less random
PRIOR = 8.0             # pull towards the starting rating, in goals of evidence
NEWCOMER = 0.15         # promoted clubs start this much worse in attack and in defence
MAX_GOALS = 10
MIN_MATCHES = 150       # per league, before anything is predicted
CALIBRATION_WEEKS = 80  # recent weeks used to calibrate live predictions
WEIGHTS = (0.0, 0.25, 0.5, 0.7, 0.85, 1.0)
MIN_CALIBRATION = 200

_FACTORIAL = np.array([math.factorial(k) for k in range(MAX_GOALS + 1)], float)


@dataclass(frozen=True)
class Match:
    league: str
    season: int  # starting year
    date: date
    home: str
    away: str
    home_goals: int
    away_goals: int
    home_shots: int | None = None  # on target
    away_shots: int | None = None
    close: tuple[float, float, float] | None = None  # closing home, draw, away odds

    @property
    def result(self) -> str:
        d = self.home_goals - self.away_goals
        return "home" if d > 0 else "away" if d < 0 else "draw"


@dataclass
class Ratings:
    base: float
    home_edge: float
    attack: dict[str, float]
    defence: dict[str, float]  # higher concedes more

    def goals(self, home: str, away: str) -> tuple[float, float]:
        return (math.exp(self.base + self.home_edge + self.attack.get(home, -NEWCOMER)
                         + self.defence.get(away, NEWCOMER)),
                math.exp(self.base + self.attack.get(away, -NEWCOMER) + self.defence.get(home, NEWCOMER)))

    def probs(self, home: str, away: str) -> Probs:
        k = np.arange(MAX_GOALS + 1)
        h, a = (np.exp(-m) * m ** k / _FACTORIAL for m in self.goals(home, away))
        table = np.outer(h, a)
        out = np.array([np.tril(table, -1).sum(), np.trace(table), np.triu(table, 1).sum()])
        return dict(zip(OUTCOMES, (out / out.sum()).tolist()))


def fit(matches: list[Match], day: date) -> Ratings | None:
    """Penalised Poisson fit on one league's matches before `day`."""
    past = [m for m in matches if day - timedelta(days=WINDOW) <= m.date < day]
    if len(past) < MIN_MATCHES:
        return None
    seasons: dict[str, set[int]] = defaultdict(set)
    for m in past:
        seasons[m.home].add(m.season)
    first = min(m.season for m in past)
    teams = sorted(seasons.keys() | {m.away for m in past})
    index = {t: i for i, t in enumerate(teams)}
    n, size = len(past), 2 + 2 * len(teams)
    h = np.array([index[m.home] for m in past])
    a = np.array([index[m.away] for m in past])
    weight = 0.5 ** (np.array([(day - m.date).days for m in past]) / HALF_LIFE)
    goals = np.array([[m.home_goals, m.away_goals] for m in past], float)
    shots = np.array([[np.nan if s is None else s for s in (m.home_shots, m.away_shots)] for m in past], float)
    ok = ~np.isnan(shots).any(axis=1)
    target = goals.copy()
    if ok.any() and shots[ok].sum() > 0:
        rate = (weight[ok] @ goals[ok].sum(axis=1)) / (weight[ok] @ shots[ok].sum(axis=1))
        target[ok] = (1 - SHOT_SHARE) * goals[ok] + SHOT_SHARE * rate * shots[ok]

    x = np.zeros((2 * n, size))
    rows = np.arange(n)
    x[:, 0] = 1
    x[:n, 1] = 1
    x[rows, 2 + h] = 1
    x[rows, 2 + len(teams) + a] = 1
    x[n + rows, 2 + a] = 1
    x[n + rows, 2 + len(teams) + h] = 1
    y, w = target.T.reshape(-1), np.tile(weight, 2)
    start = np.array([0.0 if first in seasons[t] else NEWCOMER for t in teams])
    prior = np.concatenate([[0, 0], -start, start])
    penalty = np.concatenate([[1e-6, 1e-6], np.full(2 * len(teams), PRIOR)])
    b = prior.copy()
    b[0] = math.log(max((w @ y) / w.sum(), 0.1))
    for _ in range(25):
        mean = np.exp(np.clip(x @ b, -4, 3))
        step = np.linalg.solve((x.T * (w * mean)) @ x + np.diag(penalty),
                               x.T @ (w * (y - mean)) - penalty * (b - prior))
        b += np.clip(step, -1, 1)
        if np.abs(step).max() < 1e-7:
            break
    k = 2 + len(teams)
    return Ratings(float(b[0]), float(b[1]), dict(zip(teams, b[2:k].tolist())), dict(zip(teams, b[k:].tolist())))


@dataclass(frozen=True)
class Calibration:
    """Corrects over- or under-confidence and the draw rate."""
    sharpness: float = 1.0
    draw: float = 0.0

    def apply(self, p: Probs) -> Probs:
        z = {k: self.sharpness * math.log(max(v, 1e-9)) + self.draw * (k == "draw") for k, v in p.items()}
        total = sum(map(math.exp, z.values()))
        return {k: math.exp(v) / total for k, v in z.items()}


def calibrate(probs: list[Probs], results: list[str]) -> Calibration:
    if len(probs) < MIN_CALIBRATION:
        return Calibration()
    logs = np.log(np.maximum([[p[o] for o in OUTCOMES] for p in probs], 1e-9))
    f = np.stack([logs, np.tile([0.0, 1.0, 0.0], (len(probs), 1))], axis=2)  # match, outcome, feature
    won = f[np.arange(len(probs)), [OUTCOMES.index(r) for r in results]]
    b = np.array([1.0, 0.0])
    for _ in range(25):
        z = f @ b
        p = np.exp(z - z.max(axis=1, keepdims=True))
        p /= p.sum(axis=1, keepdims=True)
        mean = np.einsum("mo,mof->mf", p, f)
        info = np.einsum("mo,mof,mog->fg", p, f, f) - mean.T @ mean
        step = np.linalg.solve(info + 1e-6 * np.eye(2), (won - mean).sum(axis=0))
        b += step
        if np.abs(step).max() < 1e-8:
            break
    return Calibration(float(b[0]), float(b[1]))


def _walk(matches: list[Match], since: date | None = None) -> list[tuple[Match, Probs]]:
    """Uncalibrated forecasts, each league refitted every Monday on earlier matches."""
    leagues: dict[str, list[Match]] = defaultdict(list)
    for m in sorted(matches, key=lambda m: (m.date, m.home)):
        leagues[m.league].append(m)
    out = []
    for games in leagues.values():
        weeks: dict[date, list[Match]] = defaultdict(list)
        for m in games:
            monday = m.date - timedelta(days=m.date.weekday())
            if since is None or monday >= since:
                weeks[monday].append(m)
        for monday, due in weeks.items():
            ratings = fit(games, monday)
            if ratings:
                out += [(m, ratings.probs(m.home, m.away)) for m in due]
    return sorted(out, key=lambda x: (x[0].date, x[0].league, x[0].home))


@dataclass
class SoccerModel:
    ratings: dict[str, Ratings]
    calibration: Calibration

    def known(self, league: str, team: str) -> bool:
        return league in self.ratings and team in self.ratings[league].attack

    def predict(self, league: str, home: str, away: str) -> Probs:
        return self.calibration.apply(self.ratings[league].probs(home, away))


def train(matches: list[Match], day: date) -> SoccerModel:
    past = [m for m in matches if m.date < day]
    checked = _walk(past, day - timedelta(weeks=CALIBRATION_WEEKS))
    ratings = {}
    for league in {m.league for m in past}:
        r = fit([m for m in past if m.league == league], day)
        if r:
            ratings[league] = r
    return SoccerModel(ratings, calibrate([p for _, p in checked], [m.result for m, _ in checked]))


@dataclass
class SoccerBacktest:
    games: int
    base_log_loss: float
    stats_log_loss: float
    predictions: list[Probs]
    market_games: int = 0
    market_log_loss: float | None = None
    pooled_log_loss: dict[float, float] = field(default_factory=dict)  # by market share
    gain_vs_market: dict[float, Interval] = field(default_factory=dict)
    tested: list[tuple[Match, Probs]] = field(default_factory=list)


def _loss(pairs: list[tuple[Match, Probs]]) -> list[float]:
    return [-math.log(p[m.result]) for m, p in pairs]


def backtest(matches: list[Match]) -> SoccerBacktest:
    """Predict every season from the third on, calibrated on earlier seasons only."""
    raw = _walk(matches)
    seasons = sorted({m.season for m, _ in raw})
    tested: list[tuple[Match, Probs]] = []
    base: list[float] = []
    for s in seasons[1:]:
        before = [(m, p) for m, p in raw if m.season < s]
        fix = calibrate([p for _, p in before], [m.result for m, _ in before])
        seen = [m.result for m, _ in before]
        rate = {o: (seen.count(o) + 1) / (len(seen) + 3) for o in OUTCOMES}
        now = [(m, fix.apply(p)) for m, p in raw if m.season == s]
        tested += now
        base += [-math.log(rate[m.result]) for m, _ in now]
    if not tested:
        raise ValueError("Not enough past matches to test on. Run: betting backfill")
    out = SoccerBacktest(len(tested), float(np.mean(base)), float(np.mean(_loss(tested))),
                         [p for _, p in tested], tested=tested)
    priced = [(m, p, devig(dict(zip(OUTCOMES, m.close)))) for m, p in tested if m.close]
    if len(priced) > 1:
        market = _loss([(m, q) for m, _, q in priced])
        out.market_games, out.market_log_loss = len(priced), float(np.mean(market))
        for w in WEIGHTS:
            pooled = _loss([(m, pool(q, p, w)) for m, p, q in priced])
            out.pooled_log_loss[w] = float(np.mean(pooled))
            out.gain_vs_market[w] = interval([a - b for a, b in zip(market, pooled)])
    return out

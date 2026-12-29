"""NFL model: how many points each team and each starting quarterback is worth.

All ratings are fitted together on final margins, so a team's rating and its
quarterback's are separated by the games others started. Settings were chosen on
2006-2015 only, so later seasons are a fair test.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from .evaluate import ModelTest, evaluate
from .models import Probs
from .odds import devig

HALF_LIFE = 250.0       # days until a game counts half
SEASON_CARRY = 0.65     # and this much less again per season back
SEASONS_USED = 3        # earlier seasons besides the current one
MAX_MARGIN = 28         # a bigger win says little more
HOME_POINTS = 2.0
BACKUP_POINTS = -4.0    # starting guess for a quarterback who has never started
PROVEN_STARTS = 16
TEAM_PRIOR, QB_PRIOR = 3.0, 12.0  # pull towards the starting guess, in games of evidence
MAX_REST = 14
FIRST_SEASON = 2002     # first one predicted, once enough earlier seasons are stored
TEST_FROM = 2016


@dataclass(frozen=True)
class Game:
    id: str
    espn: str
    season: int
    date: date
    home: str
    away: str
    margin: int | None  # home minus away points; None before the game
    neutral: bool
    home_qb: str        # player id, "" when unknown
    away_qb: str
    home_qb_name: str
    away_qb_name: str
    home_rest: int      # days since the last game
    away_rest: int
    close: tuple[float, float] | None  # closing home and away odds


@dataclass
class Ratings:
    teams: dict[str, int]  # position in `coef`
    qbs: dict[str, int]
    coef: np.ndarray       # home advantage first

    def qb(self, player: str) -> float:
        return float(self.coef[self.qbs[player]]) if player in self.qbs else BACKUP_POINTS

    def _team(self, name: str) -> float:
        return float(self.coef[self.teams[name]]) if name in self.teams else 0.0

    def margin(self, g: Game) -> float:
        """Points the home team is expected to win by."""
        return ((0.0 if g.neutral else float(self.coef[0])) + self._team(g.home) - self._team(g.away)
                + self.qb(g.home_qb) - self.qb(g.away_qb))


def fit(games: list[Game], day: date) -> Ratings | None:
    """Uses only games played before `day`."""
    season = day.year if day.month >= 7 else day.year - 1
    past = [g for g in games if g.margin is not None and g.date < day and g.season >= season - SEASONS_USED]
    if not past:
        return None
    names = sorted({t for g in past for t in (g.home, g.away)})
    starts = Counter(q for g in past for q in (g.home_qb, g.away_qb) if q)
    teams = {t: 1 + i for i, t in enumerate(names)}
    qbs = {q: 1 + len(teams) + i for i, q in enumerate(starts)}
    prior = np.concatenate([[HOME_POINTS], np.zeros(len(teams)),
                            [BACKUP_POINTS * (1 - min(n, PROVEN_STARTS) / PROVEN_STARTS) for n in starts.values()]])
    pull = np.concatenate([[1.0], np.full(len(teams), TEAM_PRIOR), np.full(len(qbs), QB_PRIOR)])
    x = np.zeros((len(past), len(prior)))
    for i, g in enumerate(past):
        x[i, 0] = not g.neutral
        x[i, teams[g.home]], x[i, teams[g.away]] = 1, -1
        if g.home_qb:
            x[i, qbs[g.home_qb]] += 1
        if g.away_qb:
            x[i, qbs[g.away_qb]] -= 1
    y = np.clip([g.margin for g in past], -MAX_MARGIN, MAX_MARGIN)
    w = np.array([0.5 ** ((day - g.date).days / HALF_LIFE) * SEASON_CARRY ** (season - g.season) for g in past])
    return Ratings(teams, qbs, np.linalg.solve((x.T * w) @ x + np.diag(pull), x.T @ (w * y) + pull * prior))


def _inputs(g: Game, margin: float) -> list[float]:
    return [margin / 7, (min(g.home_rest, MAX_REST) - min(g.away_rest, MAX_REST)) / 7]


def _calibrate(walked: list[tuple[Game, float]]) -> np.ndarray:
    """Turns expected margin and extra rest into a win chance, learned from past forecasts."""
    x = np.array([_inputs(g, m) for g, m in walked if g.margin])
    y = np.array([g.margin > 0 for g, _ in walked if g.margin], float)
    b = np.zeros(2)
    for _ in range(20):
        p = 1 / (1 + np.exp(-x @ b))
        b -= np.linalg.solve((x.T * (p * (1 - p))) @ x + 1e-3 * np.eye(2), x.T @ (p - y) + 1e-3 * b)
    return b


def _chance(b: np.ndarray, g: Game, margin: float) -> Probs:
    p = float(1 / (1 + np.exp(-np.dot(_inputs(g, margin), b))))
    return {"home": p, "away": 1 - p}


def _walk(games: list[Game]) -> list[tuple[Game, float]]:
    """Expected margins, refitted every Tuesday on earlier games."""
    weeks: dict[date, list[Game]] = {}
    for g in sorted(games, key=lambda g: (g.date, g.id)):
        if g.margin is not None and g.season >= FIRST_SEASON:
            weeks.setdefault(g.date - timedelta(days=(g.date.weekday() - 1) % 7), []).append(g)
    out = []
    for tuesday, due in weeks.items():
        ratings = fit(games, tuesday)
        if ratings:
            out += [(g, ratings.margin(g)) for g in due]
    return out


@dataclass
class NFLModel:
    ratings: Ratings
    weights: np.ndarray

    def predict(self, g: Game) -> Probs:
        return _chance(self.weights, g, self.ratings.margin(g))


def train(games: list[Game], day: date) -> NFLModel:
    past = [g for g in games if g.margin is not None and g.date < day]
    ratings = fit(past, day)
    if ratings is None:
        raise ValueError("no recent NFL games stored")
    return NFLModel(ratings, _calibrate(_walk(past)))


def backtest(games: list[Game], first: int = TEST_FROM) -> ModelTest:
    """Predict every season from `first` on, calibrated on earlier seasons only. Ties are left out."""
    walked = [(g, m) for g, m in _walk(games) if g.margin]
    base, stats, market, results = [], [], [], []
    for s in sorted({g.season for g, _ in walked if g.season >= first}):
        before = [(g, m) for g, m in walked if g.season < s]
        if not before:
            continue
        b = _calibrate(before)
        rate = sum(g.margin > 0 for g, _ in before) / len(before)
        for g, m in walked:
            if g.season == s:
                base.append({"home": rate, "away": 1 - rate})
                stats.append(_chance(b, g, m))
                market.append(devig(dict(zip(("home", "away"), g.close))) if g.close else None)
                results.append("home" if g.margin > 0 else "away")
    return evaluate(base, stats, market, results)

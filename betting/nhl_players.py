"""Starting goalies and skaters: who is playing, and how good they have been so far."""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date

from .nhl_types import Game

SHOTS_PER_GAME = 30
LEAGUE_SAVE = 0.90            # starting value, then tracked from the data
GOALIE_PRIOR_SHOTS = 1500     # shots of league-average play mixed into every rating
GOALIE_DECAY = 0.985          # per appearance: a game 46 appearances ago counts half
SKATER_PRIOR_GAMES = 20
SKATER_DECAY = 0.98           # per game
# Offence produced in a game, in goals: goals, assists and shots.
W_GOAL, W_ASSIST, W_SHOT = 0.5, 0.35, 0.03
REPLACEMENT = {"F": 0.22, "D": 0.14}  # typical fill-in, same units
RECENT_STARTS = 10


@dataclass(frozen=True)
class Goalie:
    id: int
    starter: bool
    shots: int = 0
    saves: int = 0
    name: str = ""


@dataclass(frozen=True)
class Skater:
    id: int
    position: str  # "F" or "D"
    goals: int = 0
    assists: int = 0
    shots: int = 0


@dataclass(frozen=True)
class Lineup:
    goalies: tuple[Goalie, ...]
    skaters: tuple[Skater, ...]

    @property
    def starter(self) -> int | None:
        return next((g.id for g in self.goalies if g.starter), None)


@dataclass
class _Team:
    starts: deque = field(default_factory=lambda: deque(maxlen=RECENT_STARTS))  # (day, goalie)
    skaters: tuple[Skater, ...] = ()


class PlayerTracker:
    """Running player ratings. Read `expected` and `features` before `update`."""

    def __init__(self):
        self.goalies: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])  # shots, saves above average
        self.skaters: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])  # games, output
        self.teams: dict[str, _Team] = {}
        self.names: dict[int, str] = {}
        self._shots, self._saves = 10000.0, 10000.0 * LEAGUE_SAVE

    def expected(self, team: str, day: date) -> Lineup | None:
        """Morning guess: last game's skaters, the regular goalie unless he played yesterday."""
        t = self.teams.get(team)
        if t is None:
            return None
        counts: dict[int, int] = defaultdict(int)
        for _, g in t.starts:
            counts[g] += 1
        if t.starts and (day - t.starts[-1][0]).days == 1 and len(counts) > 1:
            counts.pop(t.starts[-1][1])
        if not counts:
            return Lineup((), t.skaters)
        pick = max(counts, key=lambda g: counts[g])
        return Lineup((Goalie(pick, True, name=self.names.get(pick, "")),), t.skaters)

    def _goalie(self, line: Lineup) -> float:
        """Goals saved per game compared with an average goalie."""
        shots, saved = self.goalies.get(line.starter, (0.0, 0.0))
        return SHOTS_PER_GAME * saved / (shots + GOALIE_PRIOR_SHOTS)

    def _skaters(self, line: Lineup) -> float:
        """Expected offence of the lineup, in goals."""
        total = 0.0
        for s in line.skaters:
            games, output = self.skaters.get(s.id, (0.0, 0.0))
            total += (output + SKATER_PRIOR_GAMES * REPLACEMENT[s.position]) / (games + SKATER_PRIOR_GAMES)
        return total

    def features(self, home: Lineup | None, away: Lineup | None) -> dict[str, float]:
        if home is None or away is None:
            return {"goalie": 0.0, "skaters": 0.0}
        return {"goalie": self._goalie(home) - self._goalie(away),
                "skaters": self._skaters(home) - self._skaters(away)}

    def update(self, game: Game, home: Lineup, away: Lineup) -> None:
        average = self._saves / self._shots
        for name, line in ((game.home, home), (game.away, away)):
            team = self.teams.setdefault(name, _Team())
            if line.starter is not None:
                team.starts.append((game.date, line.starter))
            team.skaters = line.skaters
            for g in line.goalies:
                self.names[g.id] = g.name
                if g.shots:
                    r = self.goalies[g.id]
                    r[0] = r[0] * GOALIE_DECAY + g.shots
                    r[1] = r[1] * GOALIE_DECAY + g.saves - average * g.shots
                    self._shots = self._shots * 0.9995 + g.shots
                    self._saves = self._saves * 0.9995 + g.saves
            for s in line.skaters:
                r = self.skaters[s.id]
                r[0] = r[0] * SKATER_DECAY + 1
                r[1] = r[1] * SKATER_DECAY + W_GOAL * s.goals + W_ASSIST * s.assists + W_SHOT * s.shots

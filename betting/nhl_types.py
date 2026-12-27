from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Game:
    id: int
    season: int
    date: date
    home: str
    away: str
    home_goals: int
    away_goals: int
    home_shots: float
    away_shots: float

    @property
    def home_won(self) -> bool:
        return self.home_goals > self.away_goals

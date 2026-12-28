"""Plain data types shared by every market."""
from dataclasses import dataclass
from datetime import datetime

Probs = dict[str, float]


@dataclass(frozen=True)
class Event:
    id: str  # "<agent>:<official id>"
    agent: str
    start: datetime  # aware, UTC
    home: str
    away: str

    def side(self, outcome: str) -> str:
        """Readable name of an outcome."""
        return {"home": self.home, "away": self.away}.get(outcome, outcome.capitalize())


@dataclass(frozen=True)
class Quote:
    book: str
    outcome: str
    odds: float  # decimal, after any trading fee


@dataclass(frozen=True)
class Bet:
    event_id: str
    outcome: str
    book: str
    odds: float
    stake: float
    p: float

from dataclasses import dataclass
from datetime import date

MAX_SPREAD = 0.10  # wider exchange markets are too thin to trust


@dataclass(frozen=True)
class Listing:
    """One source's prices for one game, keyed by that source's team names."""
    book: str
    day: date  # Toronto calendar day of the start
    odds: dict[str, float]


def exchange_odds(ask: float, fee_rate: float) -> float:
    """Decimal odds of buying at `ask`, after a fee of rate * p * (1 - p)."""
    return 1 / (ask + fee_rate * ask * (1 - ask))

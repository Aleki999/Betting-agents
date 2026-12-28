"""What a market must provide. Everything else is shared, so markets stay comparable."""
from datetime import datetime
from typing import Protocol

from ..models import Event, Probs, Quote


class MarketAgent(Protocol):
    key: str
    predicts: bool   # False: prices and results only, no model
    has_paid: bool   # sportsbook prices are available
    hours: float     # how far ahead a daily run looks

    def upcoming(self, now: datetime, until: datetime) -> list[Event]:
        """Events starting after `now` and by `until`."""

    def quotes(self, events: list[Event], paid: bool = True) -> tuple[dict[str, list[Quote]], list[str]]:
        """Prices per event id, plus a warning for each source that failed.
        `paid=False` skips sources that cost credits."""

    def stats(self, event: Event) -> Probs:
        """Model probability from past data only, without looking at prices."""

    def context(self, event: Event) -> str:
        """Short statistics summary handed to the research step."""

    def assumptions(self, event: Event) -> str:
        """What the model takes for granted and you should check, or an empty string."""

    def result(self, event: Event, now: datetime) -> str | None:
        """Winning outcome, 'void', or None while undecided."""

"""What a market must provide. Everything else is shared, so markets stay comparable."""
from datetime import datetime
from typing import Protocol

from ..models import Event, Probs, Quote


class MarketAgent(Protocol):
    key: str

    def upcoming(self, now: datetime, until: datetime) -> list[Event]:
        """Events starting after `now` and by `until`."""

    def quotes(self, events: list[Event]) -> tuple[dict[str, list[Quote]], list[str]]:
        """Prices per event id, plus a warning for each source that failed."""

    def stats(self, event: Event) -> Probs:
        """Model probability from past data only, without looking at prices."""

    def context(self, event: Event) -> str:
        """Short statistics summary handed to the research step."""

    def assumptions(self, event: Event) -> str:
        """What the model takes for granted and you should check, or an empty string."""

    def result(self, event: Event, now: datetime) -> str | None:
        """Winning outcome, 'void', or None while undecided."""

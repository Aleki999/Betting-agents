"""Schedule and results shared by every sport followed through ESPN."""
from datetime import datetime, timedelta

from ..feeds import espn
from ..models import Event
from ..store import LOCAL
from ..feeds.common import DRAW

VOID_AFTER = timedelta(hours=48)


class EspnAgent:
    key: str
    draws = False           # is a draw a bettable outcome?
    leagues: dict[str, str]  # league key -> ESPN path; the key "" means the sport has one league

    def _event_id(self, league: str, game_id: str) -> str:
        return ":".join(x for x in (self.key, league, game_id) if x)

    @staticmethod
    def league(event: Event) -> str:
        parts = event.id.split(":")
        return parts[1] if len(parts) == 3 else ""

    def upcoming(self, now: datetime, until: datetime) -> list[Event]:
        out = {}
        for league, path in self.leagues.items():
            day = now.astimezone(LOCAL).date()
            while day <= until.astimezone(LOCAL).date():
                for g in espn.parse(espn.fetch(path, day)):
                    if now < g.start <= until and not g.done and not g.off:
                        eid = self._event_id(league, g.id)
                        out[eid] = Event(eid, self.key, g.start, g.home, g.away)
                day += timedelta(days=1)
        return sorted(out.values(), key=lambda e: (e.start, e.id))

    def result(self, event: Event, now: datetime) -> str | None:
        path = self.all_leagues[self.league(event)]
        for g in espn.parse(espn.fetch(path, event.start.astimezone(LOCAL).date())):
            if g.id == event.id.rsplit(":", 1)[1]:
                if g.off:
                    return "void"
                if g.done:
                    d = g.home_score - g.away_score
                    return "home" if d > 0 else "away" if d < 0 else DRAW if self.draws else "void"
        return "void" if now - event.start > VOID_AFTER else None

    @property
    def all_leagues(self) -> dict[str, str]:
        """Also leagues no longer followed, so their open events still get graded."""
        return self.leagues

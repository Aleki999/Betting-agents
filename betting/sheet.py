"""The daily pick sheet, in Markdown."""
from collections.abc import Collection
from datetime import datetime

from .models import Quote
from .odds import min_odds
from .store import LOCAL, Store
from .strategy import MIN_EV, best_quote, usable_quotes

HEAD = ("| Version | {home} | {away} | Side to watch | Bet only at or above | Best price | Verdict |\n"
        "|---|---|---|---|---|---|---|")


def render(store: Store, agent: str, start: datetime, end: datetime, bettable: Collection[str]) -> str:
    events = store.events_between(agent, start, end)
    out = [f"# {agent.upper()} picks, {start.astimezone(LOCAL):%a %b %-d %Y}", "",
           "A = market odds only. B = A plus the stats model. C = B plus AI research. "
           "Odds are decimal. Stakes are paper money from a 1000 bankroll.", ""]
    unavailable = False
    for e in events:
        out += [f"## {e.away} at {e.home}, {e.start.astimezone(LOCAL):%-I:%M %p} Toronto time", "",
                HEAD.format(home=e.home, away=e.away)]
        names = {"home": e.home, "away": e.away}
        note = ""
        for variant, (probs, ts, text) in store.predictions(e.id).items():
            note = text or note
            quotes: list[Quote] = store.quotes_at(e.id, ts)
            best = best_quote(probs, usable_quotes(quotes, {q.book for q in quotes} - set(bettable)))
            bet = store.bet(e.id, variant)
            star = "" if best.book in bettable else "*"
            unavailable |= bool(star)
            out.append(
                f"| {variant} | {probs['home']:.1%} | {probs['away']:.1%} | {names[best.outcome]} "
                f"| {min_odds(probs[best.outcome], MIN_EV):.2f} | {best.odds:.2f} {best.book}{star} "
                f"| {f'**BET** {bet.stake:.2f}' if bet else 'PASS'} |")
        out += ["", f"Research: {note}", ""] if note else [""]
    if not events:
        out.append("No predicted games in this window.")
    if unavailable:
        out.append("\\* Price shown for comparison, not available to you. "
                   "Bet by hand only if one of your books reaches the minimum odds.")
    return "\n".join(out) + "\n"

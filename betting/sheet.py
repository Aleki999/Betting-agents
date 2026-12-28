"""The daily pick sheet, in Markdown."""
from collections.abc import Collection
from datetime import datetime

from .models import Quote
from .odds import min_odds
from .store import LOCAL, Store
from .strategy import MIN_EV, best_quote, usable_quotes

ORDER = ("home", "draw", "away")


def render(store: Store, agent: str, start: datetime, end: datetime, bettable: Collection[str]) -> str:
    events = store.events_between(agent, start, end)
    out = [f"# {agent.upper()} picks, {start.astimezone(LOCAL):%a %b %-d %Y}", "",
           "A = market odds only. B = A plus the stats model. C = B plus AI research. "
           "\"Bet at 2.10+\" means skip it if your book pays less than 2.10. "
           "Odds are decimal. Stakes are paper money from a 1000 bankroll.", "",
           "**B did not beat A on past seasons, so its bets are an experiment, not advice.**", ""]
    unavailable = False
    for e in events:
        out += [f"## {e.away} at {e.home}, {e.start.astimezone(LOCAL):%-I:%M %p} Toronto time", ""]
        predictions = store.predictions(e.id)
        first = next(iter(predictions.values()))[0]
        shown = [o for o in ORDER if o in first]
        out += ["| " + " | ".join(["Version", *map(e.side, shown), "Best value seen", "Verdict"]) + " |",
                "|" + "---|" * (len(shown) + 3)]
        notes = []
        for variant, (probs, ts, text) in predictions.items():
            if text:
                notes.append(f"{'Research' if variant == 'C' else 'Model assumes'}: {text}")
            quotes: list[Quote] = store.quotes_at(e.id, ts)
            best = best_quote(probs, usable_quotes(quotes, {q.book for q in quotes} - set(bettable)))
            bet = store.bet(e.id, variant)
            star = "" if best.book in bettable else "*"
            unavailable |= bool(star)
            sides = " | ".join(f"{probs[o]:.1%}, bet at {min_odds(probs[o], MIN_EV):.2f}+"
                               for o in shown)
            out.append(f"| {variant} | {sides} | {e.side(best.outcome)} {best.odds:.2f} {best.book}{star} "
                       f"| {f'**BET** {bet.stake:.2f}' if bet else 'PASS'} |")
        out += [""] + [line for n in notes for line in (n, "")]
    if not events:
        out.append("No predicted games in this window.")
    if unavailable:
        out.append("\\* Price shown for comparison, not available to you. "
                   "Bet by hand only if one of your books reaches the minimum odds.")
    return "\n".join(out) + "\n"

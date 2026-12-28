"""The steps every market shares: predict, snapshot closing prices, settle."""
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .agents.base import MarketAgent
from .models import Event, Probs
from .odds import consensus, pool
from .research import Forecast, Researcher
from .store import LOCAL, Store
from .strategy import Candidate, decide

MARKET_WEIGHT = 0.7            # version B: share given to the market
LEAD = timedelta(minutes=15)   # leave time to finish before the start
RESEARCH_WORKERS = 4


def run_picks(agent: MarketAgent, store: Store, researcher: Researcher | None, now: datetime,
              within: timedelta, bettable: Collection[str]) -> list[str]:
    """Predict and paper-bet every new event. Returns warnings."""
    events = [e for e in agent.upcoming(now + LEAD, now + within) if not store.has_prediction(e.id)]
    if not events:
        return []
    quotes, warnings = agent.quotes(events)

    forecasts: dict[str, dict[str, Probs]] = {}
    for e in events:
        market = consensus(quotes[e.id])
        if market is None:
            warnings.append(f"{e.away} at {e.home}: no prices yet, run again later")
            continue
        forecasts[e.id] = {"A": market, "B": pool(market, agent.stats(e), MARKET_WEIGHT)}
    events = [e for e in events if e.id in forecasts]

    notes = {(e.id, "B"): agent.assumptions(e) for e in events}
    if researcher:
        def ask(job: tuple[Event, Probs, str]) -> Forecast | str:
            try:
                return researcher.forecast(*job)
            except Exception as err:  # one failed lookup must not cost the other versions
                return f"{job[0].away} at {job[0].home}: no research ({type(err).__name__}: {err})"
        jobs = [(e, forecasts[e.id]["B"], agent.context(e)) for e in events]
        with ThreadPoolExecutor(RESEARCH_WORKERS) as workers:
            for e, answer in zip(events, workers.map(ask, jobs)):
                if isinstance(answer, str):
                    warnings.append(answer)
                else:
                    forecasts[e.id]["C"], notes[e.id, "C"] = answer.probs, answer.note

    for e in events:
        store.add_event(e)
        store.add_quotes(e.id, quotes[e.id], now)
        for variant, probs in forecasts[e.id].items():
            store.add_prediction(e.id, variant, probs, now, notes.get((e.id, variant), ""))

    reference = {q.book for e in events for q in quotes[e.id]} - set(bettable)
    days: dict = {}
    for e in events:
        days.setdefault(e.start.astimezone(LOCAL).date(), []).append(e)
    for same_day in days.values():
        for variant in ("A", "B", "C"):
            options = [Candidate(e.id, forecasts[e.id][variant], quotes[e.id])
                       for e in same_day if variant in forecasts[e.id]]
            for bet in decide(options, store.bankroll(agent.key, variant),
                              store.staked_on(agent.key, variant, same_day[0].start), reference):
                store.add_bet(bet, variant, now)
    return warnings


def run_snapshot(agent: MarketAgent, store: Store, now: datetime, before: timedelta) -> list[str]:
    """Record prices for events we follow that are about to start, to measure closing-line value.

    Free sources are enough: the fair closing price comes from the exchanges.
    """
    events = [e for e in agent.upcoming(now, now + before) if store.has_prediction(e.id) or store.has_quotes(e.id)]
    if not events:
        return []
    quotes, warnings = agent.quotes(events, paid=False)
    for e in events:
        store.add_event(e)
        store.add_quotes(e.id, quotes[e.id], now)
    return warnings


def run_settle(agent: MarketAgent, store: Store, now: datetime) -> int:
    done = 0
    for e in store.unsettled(agent.key, now):
        result = agent.result(e, now)
        if result:
            store.settle(e.id, result)
            done += 1
    return done

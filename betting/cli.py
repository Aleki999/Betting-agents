"""Command line: betting backfill | market-history | backtest | picks | snapshot | settle | report | compare"""
import argparse
import csv
import os
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .agents.base import MarketAgent
from .agents.esports import EsportsAgent
from .agents.nfl import NFLAgent
from .agents.nhl import NHLAgent, team_code
from .agents.soccer import SoccerAgent
from .books import book_table, value_now
from .esports_model import backtest as esports_backtest
from .evaluate import ModelTest
from .feeds import kalshi_history
from .feeds.http import FeedError
from .nhl_model import Backtest, backtest
from .pipeline import run_picks, run_settle, run_snapshot
from .research import Researcher
from .scoring import MIN_BETS, MIN_GAMES, interval, scoreboard
from .sheet import render
from .soccer_model import backtest as soccer_backtest
from .store import LOCAL, Store

ESPORTS = ("lol", "cs2")
SPORTS = ("nhl", "soccer", "nfl", *ESPORTS)
ESPORTS_START = date(2025, 9, 1)  # Polymarket lists few matches before this
COMPARE_HOURS = 24.0  # at least; a sport may look further ahead


def load_closing(path: Path) -> dict[tuple[str, str, str], tuple[float, float]]:
    """CSV with date,home,away,home_odds,away_odds (decimal odds)."""
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            home, away = team_code(row["home"]), team_code(row["away"])
            if not home or not away:
                raise SystemExit(f"{path} line {n}: unknown team in {row['away']} at {row['home']}")
            odds = float(row["home_odds"]), float(row["away_odds"])
            if not all(1 < o < 50 for o in odds):
                raise SystemExit(f"{path} line {n}: odds must be decimal, like 1.91")
            out[date.fromisoformat(row["date"]).isoformat(), home, away] = odds
    return out


def _gain(r: Backtest | ModelTest, w: float) -> str:
    if w == 1 or w not in r.gain_vs_market:
        return ""
    low, mean, high = (1000 * v for v in r.gain_vs_market[w])
    return f"   gain over market x1000: {mean:+.2f} (95% range {low:+.2f} to {high:+.2f})"


def print_backtest(r: Backtest) -> None:
    print(f"Games predicted: {r.games} (each season uses a model trained on earlier seasons only)")
    print("Log loss, lower is better:")
    print(f"  always guess the home-win rate  {r.home_rate_log_loss:.4f}")
    print(f"  stats model                     {r.stats_log_loss:.4f}")
    print("Calibration (predicted home win -> actual, games):")
    for predicted, actual, n in r.calibration:
        print(f"  {predicted:.0%} -> {actual:.0%}  ({n})")
    print_market(r)


def print_match_backtest(r: ModelTest, guess: str) -> None:
    print(f"Matches predicted: {r.games} (from earlier matches only)")
    print("Log loss, lower is better:")
    print(f"  {guess}  {r.base_log_loss:.4f}")
    print(f"  {'stats model':<{len(guess)}}  {r.stats_log_loss:.4f}")
    print_market(r)


def print_market(r: Backtest | ModelTest) -> None:
    if r.market_games:
        print(f"Against market prices on {r.market_games} games, log loss:")
        print(f"  market {r.market_log_loss:.4f}")
        for w, loss in r.pooled_log_loss.items():
            print(f"  {w:.0%} market, {1 - w:.0%} stats: {loss:.4f}{_gain(r, w)}")


def print_report(store: Store, agent: str) -> None:
    def span(x, scale=1.0, unit=""):
        return "n/a" if x is None else \
            f"{x[1] * scale:+.2f}{unit} (95% range {x[0] * scale:+.2f} to {x[2] * scale:+.2f})"
    names = {"A": "market odds only", "B": "+ stats model", "C": "+ AI research"}
    for v, s in scoreboard(store, agent).items():
        print(f"\n{v}  {names[v]}: {s.verdict}")
        print(f"   graded games {s.games}" + (
            f", log loss {s.log_loss:.4f}, Brier {s.brier:.4f}" if s.games else ""))
        if v != "A":
            prev = chr(ord(v) - 1)
            print(f"   gain over {prev} on {s.shared_with_previous} shared games: "
                  f"{span(s.gain_vs_previous, 1000)} (log loss x1000, positive is better)")
        print(f"   paper bets {s.bets}, staked {s.staked:.2f}, profit {s.profit:+.2f}, "
              f"bankroll {store.bankroll(agent, v):.2f}")
        print(f"   return per bet {span(s.roi, 100, '%')}")
        print(f"   beat the closing price by {span(s.clv, 100, '%')} on {s.clv_bets} bets")
    print(f"\nA verdict needs {MIN_GAMES} graded games and {MIN_BETS} bets with a closing price.")


def print_compare(store: Store, agent: str, books: list[str], found: list, games: int) -> None:
    print(f"Prices at your books worth at least 3% now, over {games} upcoming games:")
    for v in found:
        print(f"  {v.event.start.astimezone(LOCAL):%a %-I:%M %p}  {v.team}  {v.odds:.2f} at {v.book}  {v.value:+.1%}")
    if not found:
        print("  none")
    table = book_table(store, agent, books)
    print("\nYour books so far (fair price = Pinnacle, Kalshi, Polymarket and betting exchanges):")
    print(f"  {'book':<26}{'games':>6}{'cut':>7}{'best price':>12}{'value bets':>12}"
          f"{'vs closing price':>28}{'return':>28}")

    def span(xs: list[float]) -> str:
        r = interval(xs)
        return f"{r[1]:+.1%} ({r[0]:+.1%} to {r[2]:+.1%})" if r else "n/a"
    for name, s in sorted(table.items(), key=lambda t: t[1].cut):
        print(f"  {name:<26}{s.games:>6}{s.cut:>7.1%}{s.best_price_share:>12.0%}{s.value_bets:>12}"
              f"{span(s.clv):>28}{span(s.returns):>28}")
    if not table:
        print("  no prices recorded yet")


def make_researcher() -> Researcher:
    import anthropic
    return Researcher(anthropic.Anthropic())


def make_agents(cfg: dict, db: str, only: str | None) -> list[MarketAgent]:
    key, regions = os.environ.get("ODDS_API_KEY"), cfg.get("regions")
    paid = set(cfg["paid_odds"]) if "paid_odds" in cfg else None
    make = {
        "nhl": lambda: NHLAgent(db, key, regions, paid),
        "soccer": lambda: SoccerAgent(db, key, regions, cfg.get("soccer_leagues"), paid),
        "nfl": lambda: NFLAgent(db, key, regions, paid),
        **{g: lambda g=g: EsportsAgent(g, db) for g in ESPORTS},
    }
    return [make[s]() for s in ([only] if only else SPORTS)]


def do_backfill(agent: MarketAgent, since: int | None, today: date) -> None:
    if agent.key == "nhl":
        print(f"NHL: stored {agent.backfill(date(since or 2022, 10, 1), today)} games")
        print(f"NHL: stored lineups for {agent.backfill_lineups()} games")
    elif agent.key == "soccer":
        print(f"SOCCER: stored {agent.backfill(since or 2018, today)} matches")
    elif agent.key in ESPORTS:
        first = date(since, 1, 1) if since else ESPORTS_START
        print(f"{agent.key.upper()}: stored {agent.backfill(first, today)} matches")


def do_picks(agent: MarketAgent, store: Store, args: argparse.Namespace, books: list[str],
             now: datetime) -> list[str]:
    today = now.astimezone(LOCAL).date()
    warnings = [] if agent.has_paid else [
        "no sportsbook prices for esports in The Odds API, so check your book's price by hand"
        if agent.key in ESPORTS else
        "no sportsbook prices, prediction markets only (needs ODDS_API_KEY, and paid_odds in config.toml)"]
    try:
        agent.refresh(today)
    except FeedError as e:
        warnings.append(f"latest results missing, using older ones: {e}")
    within = timedelta(hours=args.hours or agent.hours)
    warnings += run_picks(agent, store, None if args.no_research else make_researcher(), now, within, books)
    text = render(store, agent.key, now, now + within, books)
    out = Path("reports") / f"{agent.key}-{today}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved to {out}")
    return warnings


def do_compare(agent: MarketAgent, store: Store, hours: float | None, books: list[str],
               now: datetime) -> list[str]:
    events = agent.upcoming(now, now + timedelta(hours=hours or max(COMPARE_HOURS, agent.hours)))
    quotes, warnings = agent.quotes(events) if events else ({}, [])
    for e in events:
        store.add_event(e)
        store.add_quotes(e.id, quotes[e.id], now)
    print(f"\n=== {agent.key.upper()} ===")
    print_compare(store, agent.key, books, value_now(events, quotes, books), len(events))
    return warnings


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="betting", description=__doc__)
    ap.add_argument("--db", default="data/betting.db")
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--sport", choices=SPORTS, help="only this sport (default: all)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("backfill", help="download past results")
    p.add_argument("--since", type=int, help="first season's starting year (default: NHL 2022, soccer 2018, esports 2025)")
    p = sub.add_parser("market-history", help="download past pre-game prices for the backtest: NHL, or --sport lol or cs2 (slow, resumable)")
    p.add_argument("--out", type=Path, default=Path("data/kalshi_nhl.csv"))
    p = sub.add_parser("backtest", help="test the stats models on past seasons")
    p.add_argument("--odds", type=Path, help="NHL only. CSV: date,home,away,home_odds,away_odds")
    p.add_argument("--lineups", choices=("expected", "known"), default="expected",
                   help="NHL only: guessed that morning, or confirmed just before the game")
    p = sub.add_parser("picks", help="predict upcoming games and write the pick sheets")
    p.add_argument("--hours", type=float)
    p.add_argument("--no-research", action="store_true", help="skip version C (no Claude API cost)")
    p = sub.add_parser("snapshot", help="record closing prices for games about to start")
    p.add_argument("--minutes", type=float, default=45)
    sub.add_parser("settle", help="grade finished games")
    sub.add_parser("report", help="show whether analysis is beating the market")
    p = sub.add_parser("compare", help="find generous prices at your books and score each book")
    p.add_argument("--hours", type=float)
    args = ap.parse_args(argv)

    cfg = tomllib.loads(Path(args.config).read_text()) if Path(args.config).exists() else {}
    books = cfg.get("books", [])
    store = Store(args.db)
    try:
        agents = make_agents(cfg, args.db, args.sport)
    except ValueError as e:
        raise SystemExit(f"Error in {args.config}: {e}")
    now = datetime.now(timezone.utc)
    warnings: list[str] = []
    failed = 0

    if args.cmd in ("picks", "report", "backtest", "backfill"):
        if args.sport and not agents[0].predicts:
            raise SystemExit(f"{args.sport.upper()} has no prediction model yet, only `compare`")
        agents = [a for a in agents if a.predicts]
    if args.cmd in ("picks", "backtest"):
        for a in agents:
            if not a.ready():
                warnings.append(f"{a.key.upper()}: no past games stored yet. Run: betting backfill")
        agents = [a for a in agents if a.ready()]
        if not agents:
            raise SystemExit("No past games stored yet. Run: betting backfill")
    if args.cmd == "compare":
        agents = [a for a in agents if a.has_paid]
        if not agents and args.sport in ESPORTS:
            raise SystemExit(f"{args.sport.upper()}: The Odds API lists no esports, so there is nothing to compare")
        if not agents:
            raise SystemExit("compare needs sportsbook prices: set ODDS_API_KEY and paid_odds (see README)")
    if args.cmd == "market-history":
        try:
            if args.sport in ESPORTS:
                print(f"{args.sport.upper()}: added prices for {agents[0].backfill_prices()} matches")
                return
            print(f"Added {kalshi_history.download('KXNHLGAME', args.out)} games to {args.out}")
        except FeedError as e:
            raise SystemExit(f"Error: {e}")
        return

    for agent in agents:
        name = agent.key.upper()
        try:
            found: list[str] = []
            if args.cmd == "backfill":
                do_backfill(agent, args.since, now.astimezone(LOCAL).date())
            elif args.cmd == "backtest":
                print(f"\n=== {name} ===")
                if agent.key == "soccer":
                    print_match_backtest(soccer_backtest(agent.matches()),
                                         "always guess the usual home, draw and away rates")
                elif agent.key in ESPORTS:
                    print_match_backtest(esports_backtest(agent.matches()), "coin flip")
                else:
                    print_backtest(backtest(agent.games(), load_closing(args.odds) if args.odds else None,
                                             agent.lineups(), args.lineups))
            elif args.cmd == "picks":
                found = do_picks(agent, store, args, books, now)
            elif args.cmd == "snapshot":
                found = run_snapshot(agent, store, now, timedelta(minutes=args.minutes))
            elif args.cmd == "settle":
                print(f"{name}: settled {run_settle(agent, store, now)} games")
            elif args.cmd == "compare":
                found = do_compare(agent, store, args.hours, books, now)
            elif args.cmd == "report":
                print(f"\n=== {name} ===")
                print_report(store, agent.key)
            warnings += [f"{name}: {w}" for w in found]
        except (FeedError, ValueError) as e:  # one sport must not stop the others
            failed += 1
            warnings.append(f"{name}: {e}")
    for w in warnings:
        print(f"Warning: {w}")
    if failed and failed == len(agents):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Command line: betting backfill | market-history | backtest | picks | snapshot | settle | report | compare"""
import argparse
import csv
import os
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .agents.nhl import NHLAgent, team_code
from .books import book_table, value_now
from .feeds import kalshi_history
from .feeds.http import FeedError
from .nhl_model import MIN_TRAIN, Backtest, backtest
from .pipeline import run_picks, run_settle, run_snapshot
from .research import Researcher
from .scoring import MIN_BETS, MIN_GAMES, interval, scoreboard
from .sheet import render
from .store import LOCAL, Store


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


def _gain(r: Backtest, w: float) -> str:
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
    if r.market_games:
        print(f"Against market prices on {r.market_games} games, log loss:")
        print(f"  market {r.market_log_loss:.4f}   stats {r.stats_log_loss_on_market_games:.4f}")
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


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="betting", description=__doc__)
    ap.add_argument("--db", default="data/betting.db")
    ap.add_argument("--config", default="config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("backfill", help="download past NHL results")
    p.add_argument("--since", type=int, default=2022, help="first season's starting year")
    p = sub.add_parser("market-history", help="download past pre-game Kalshi prices (slow, resumable)")
    p.add_argument("--out", type=Path, default=Path("data/kalshi_nhl.csv"))
    p = sub.add_parser("backtest", help="test the stats model on past seasons")
    p.add_argument("--odds", type=Path, help="CSV: date,home,away,home_odds,away_odds")
    p.add_argument("--lineups", choices=("expected", "known"), default="expected",
                   help="guessed that morning, or confirmed just before the game")
    p = sub.add_parser("picks", help="predict upcoming games and write the pick sheet")
    p.add_argument("--hours", type=float, default=14)
    p.add_argument("--no-research", action="store_true", help="skip version C (no Claude API cost)")
    p = sub.add_parser("snapshot", help="record closing prices for games about to start")
    p.add_argument("--minutes", type=float, default=45)
    sub.add_parser("settle", help="grade finished games")
    sub.add_parser("report", help="show whether analysis is beating the market")
    p = sub.add_parser("compare", help="find generous prices at your books and score each book")
    p.add_argument("--hours", type=float, default=36)
    args = ap.parse_args(argv)

    cfg = tomllib.loads(Path(args.config).read_text()) if Path(args.config).exists() else {}
    store = Store(args.db)
    agent = NHLAgent(args.db, os.environ.get("ODDS_API_KEY"), cfg.get("regions"))
    now = datetime.now(timezone.utc)
    today = now.astimezone(LOCAL).date()
    warnings: list[str] = []
    try:
        if args.cmd == "backfill":
            print(f"Stored {agent.backfill(date(args.since, 10, 1), today)} games")
            print(f"Stored lineups for {agent.backfill_lineups()} games")
        elif args.cmd == "market-history":
            print(f"Added {kalshi_history.download('KXNHLGAME', args.out)} games to {args.out}")
        elif args.cmd == "backtest":
            print_backtest(backtest(agent.games(), load_closing(args.odds) if args.odds else None,
                                     agent.lineups(), args.lineups))
        elif args.cmd == "picks":
            if len(agent.games()) < MIN_TRAIN:
                raise SystemExit("No past games stored yet. Run: betting backfill")
            agent.refresh(today)
            within = timedelta(hours=args.hours)
            if "the odds api" not in agent.sources:
                warnings.append("ODDS_API_KEY is not set: no sportsbook prices, prediction markets only")
            warnings += run_picks(agent, store, None if args.no_research else make_researcher(),
                                  now, within, cfg.get("books", []))
            text = render(store, agent.key, now, now + within, cfg.get("books", []))
            out = Path("reports") / f"{agent.key}-{today}.md"
            out.parent.mkdir(exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(text)
            print(f"Saved to {out}")
        elif args.cmd == "snapshot":
            warnings += run_snapshot(agent, store, now, timedelta(minutes=args.minutes))
        elif args.cmd == "settle":
            print(f"Settled {run_settle(agent, store, now)} games")
        elif args.cmd == "compare":
            if "the odds api" not in agent.sources:
                raise SystemExit("compare needs sportsbook prices: set ODDS_API_KEY (see README)")
            events = agent.upcoming(now, now + timedelta(hours=args.hours))
            quotes, warnings = agent.quotes(events) if events else ({}, [])
            for e in events:
                store.add_event(e)
                store.add_quotes(e.id, quotes[e.id], now)
            books = cfg.get("books", [])
            print_compare(store, agent.key, books, value_now(events, quotes, books), len(events))
        elif args.cmd == "report":
            print_report(store, agent.key)
    except (FeedError, ValueError) as e:
        raise SystemExit(f"Error: {e}")
    for w in warnings:
        print(f"Warning: {w}")


if __name__ == "__main__":
    main()

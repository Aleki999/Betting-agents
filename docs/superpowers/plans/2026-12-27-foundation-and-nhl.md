# Foundation and NHL Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Daily NHL predictions in three versions, paper-bet and graded against the market.

**Architecture:** Pure maths and strategy modules, one SQLite store, thin feed clients, and a `MarketAgent` interface the NHL agent implements.

**Tech Stack:** Python >= 3.11, numpy, requests, anthropic, pytest.

**Spec:** docs/superpowers/specs/2026-12-27-betting-agents-design.md

## Global Constraints
- Odds are decimal; probabilities are `dict[outcome, float]`; times are aware UTC datetimes.
- 3% min EV, 1/4 Kelly, 1% per bet, 5% per day, bankroll 1000, CLV window 90 min.
- Never place a real bet.

## Review Focus
- Game already started or in progress: no prediction, no quote used.
- Same teams on consecutive days: quotes must attach to the right game.
- One feed down or research failing: other versions still published, failure shown.
- Running `picks` twice: no duplicate or changed predictions or bets.
- Postponed game: bet voided, stake returned.

## Tasks
- [ ] 1. `betting/odds.py`: `devig(odds)`, `consensus(quotes)`, `pool(a, b, weight_a)`, `clamp_shift(base, new, cap)`, `ev(p, odds)`, `kelly(p, odds)`. Tests in `tests/test_odds.py`.
- [ ] 2. `betting/strategy.py`: `decide(candidates, bankroll, already_staked) -> list[Bet]`. Tests: threshold, caps, reference books.
- [ ] 3. `betting/store.py`: `Store(path)`; predictions immutable by trigger; settle, void, closing quotes.
- [ ] 4. `betting/scoring.py`: `scoreboard(store, agent)`: log loss, paired differences, ROI, CLV, checkpoint verdict.
- [ ] 5. `betting/nhl_model.py` and `backtest`: features use earlier games only; walk-forward by season.
- [ ] 6. `betting/research.py`: Claude with web search, structured forecast, capped shift, failures return None.
- [ ] 7. `betting/feeds/`: NHL, Kalshi, Polymarket, The Odds API; parsers tested on captured responses.
- [ ] 8. `betting/agents/nhl.py`, `betting/pipeline.py`, `betting/cli.py`, README: `backfill`, `backtest`, `picks`, `snapshot`, `settle`, `report`.

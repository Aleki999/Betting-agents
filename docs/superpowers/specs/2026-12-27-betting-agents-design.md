# Betting agents: design (foundation + NHL)

## Why
Measure how much analysing data beforehand improves bets over market odds, one
market at a time. Paper money first. The owner may place bets by hand from the
published predictions. The system never places a real bet.

## What it does
Each market has one agent. All agents share one pipeline:
collect -> estimate probability -> compare with odds -> decide -> log -> grade.

Every event gets a prediction, bet or not, in three versions:

| Version | Uses |
|---|---|
| A | Market odds only: median of the vig-free probabilities of all sources |
| B | A pooled with a stats model |
| C | B adjusted by AI web research, with a capped shift |

B minus A is the value of data. C minus B is the value of AI research.

The pick sheet shows, for every event: probabilities, the lowest odds worth
taking, best price and book, BET or PASS, and suggested stake.

## Rules
- Bet only when expected profit >= 3% of stake, at most one bet per event per version.
- Stake = 1/4 Kelly, max 1% of bankroll per bet, 5% per day per version.
- Each version has its own paper bankroll, starting at 1000.
- Predictions are written once, before the start, and cannot be edited.
- All versions of one event use the same odds snapshot.
- Closing-line value (CLV) uses the last snapshot taken after the pick and
  within 90 minutes of the start.
- Research is graded on upcoming games only: the model may know past results.
- A single price source is enough for version A. The sheet names the best price.
- Checkpoint: a version passes with >= 300 graded games, >= 100 bets with CLV,
  log loss better than A (95% interval clear of zero; not applied to A itself),
  and mean CLV above zero (95% interval).

## Approaches considered
1. **Shared pipeline with per-market plug-ins (chosen).** Same rules everywhere, so markets are comparable.
2. One independent bot per market: faster to start, results not comparable.
3. One AI agent that does everything: flexible, but cannot be backtested or separated into A/B/C.

## Non-goals for now
Automatic real-money betting, parlays, other markets. Order after the NHL
checkpoint: soccer, NFL, esports, CHL, politics, small manual stakes, parlays.

## Builder's calls
Python, SQLite, command line. Kalshi and Polymarket are read for prices only.
Default pool for B is 70% market, 30% stats until historical odds allow fitting it.
NHL stats model: Elo, recent goal and shot difference, back-to-backs. Goalies and
injuries are left to version C in this first build.

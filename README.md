# Betting agents

Agents that predict events, compare their probabilities with market odds, and
grade themselves with paper money. The question they answer: **does analysing
data beforehand beat the market, and by how much?**

The NHL agent is the first. It never places a real bet. It publishes a pick for
every game, and you can bet by hand if you choose.

## Three versions of every prediction

| Version | Uses |
|---|---|
| A | Market odds only |
| B | A plus a stats model (team rating, recent goals and shots, back-to-backs, starting goalies, skaters) |
| C | B plus AI web research (starting goalies, injuries, news) |

B minus A shows what data is worth. C minus B shows what AI research is worth.

## Setup on a Mac

Needs Python 3.11 or newer from https://www.python.org/downloads/. Use your home folder,
because macOS blocks scheduled jobs from Desktop, Documents and Downloads.

```bash
cd ~ && git clone https://github.com/Aleki999/Betting-agents.git && ./Betting-agents/setup_mac.sh
```

It asks for your odds key, downloads past games and starts a daily schedule: grading at
6:10, picks at 10:10, book comparison at 17:10, closing prices every 30 minutes. Jobs
missed while the Mac sleeps run once when it wakes; jobs missed while it is off do not run.
Results are in `reports/` and `logs/`. `./stop_mac.sh` removes the schedule.

## Setup elsewhere

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
```

| Needed for | What | Required? |
|---|---|---|
| Kalshi and Polymarket prices, NHL data | nothing | |
| Canadian sportsbook prices | `ODDS_API_KEY` from https://the-odds-api.com (free plan: 500 credits a month) | recommended |
| Version C | `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart` | optional, costs money per game |

Edit `config.toml` so it lists only books you have an account with.

Then load past games once (can take 30 minutes or more, safe to stop and repeat):

```bash
betting backfill
```

## Daily use

| Command | When | What it does |
|---|---|---|
| `betting picks` | once a day, before the first game | predicts every game in the next 14 hours, writes `reports/nhl-<date>.md` |
| `betting picks --no-research` | instead, to skip version C | same, with no Claude API cost |
| `betting compare` | once a day, and before you bet | lists generous prices at your books, scores each book |
| `betting snapshot` | every 30 minutes | records closing prices of games about to start |
| `betting settle` | every morning | grades finished games |
| `betting report` | any time | shows whether B and C beat A |

A prediction is locked once made. Running `picks` again only adds new games.
`snapshot` uses odds credits only when a game you follow starts within 45 minutes.

On a Mac, `setup_mac.sh` does this for you. Example schedule for `crontab -e` on Linux, with your own path, on a computer set to Toronto time:

```
0 10 * * *    cd /path/to/Betting-agents && .venv/bin/betting picks
*/30 * * * *  cd /path/to/Betting-agents && .venv/bin/betting snapshot
0 17 * * *    cd /path/to/Betting-agents && .venv/bin/betting compare
0 6 * * *     cd /path/to/Betting-agents && .venv/bin/betting settle
```

Each price check costs 2 credits (one per region). This schedule uses about 4 a day
plus 2 for each different game start time, so a busy month comes close to the free 500.

## Comparing sportsbooks

`betting compare` makes no prediction. It takes the fair price from sources that are
hard to beat (Pinnacle, Kalshi, Polymarket, betting exchanges) and lists every price at
your books that pays at least 3% more than fair. For each book it then tracks:

- **cut**: the book's built-in margin. Lower is better.
- **best price**: how often none of your other books pays more.
- **value bets**: games where it was generous, one bet per game at most.
- **vs closing price**: how those bets compare with the fair price just before the game.
  Above zero, range included, is the first real sign of an edge.
- **return**: what those bets earned at one unit each. Very noisy for the first few hundred.

Check the price at the book itself before betting: a generous price is often old, a
mistake, or gone within minutes. Books may also limit accounts that win this way.

## Reading the pick sheet

- **57.6%, bet at 1.79+**: the version gives this team a 57.6% chance, and 1.79 is
  the lowest price that still leaves a 3% expected profit. If your book pays less, skip it.
- **Model assumes: expected starters**: goalies guessed from recent starts, right about
  two times in three. If the confirmed starter differs, skip the game.
- **PASS** is the normal answer. Most prices are fair.
- `*` marks a price shown for comparison that you cannot bet, such as Kalshi.

## Betting rules

At least 3% expected profit, a quarter of the Kelly stake, at most 1% of the
bankroll per bet and 5% per day. Each version has its own 1000 paper bankroll.

## When to believe it

`betting report` says PASS only after 300 graded games and 100 bets with closing
prices, and only if the version predicts better than the market and beats closing
prices, both beyond normal luck. Until then, treat every pick as unproven.

## Testing on past seasons

```bash
betting market-history
```

downloads pre-game Kalshi prices of past games (slow, can be stopped and resumed). Then:

```bash
betting backtest --odds data/kalshi_nhl.csv
```

Add `--lineups known` to test with the players who really dressed instead of a morning guess.

Result on 2,077 games from April 2025 to December 2026: the market alone predicts
better than the stats model, and mixing the two showed no measurable gain.

You can pass any CSV with `date,home,away,home_odds,away_odds` in decimal odds.
Version C is never backtested: the AI may already know old results.

## Adding a market

Write one class with the methods in `betting/agents/base.py`. Betting rules,
ledger, grading and reports are shared.

Design: `docs/superpowers/specs/`. Tests: `pytest`.

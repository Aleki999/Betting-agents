# Betting agents

Agents that predict events, compare their probabilities with market odds, and
grade themselves with paper money. The question they answer: **does analysing
data beforehand beat the market, and by how much?**

No agent ever places a real bet. Each publishes a pick for every game, and you can
bet by hand if you choose.

| Sport | Predicts | Compares sportsbooks |
|---|---|---|
| NHL | winner | yes |
| Soccer: Premier League, La Liga, Bundesliga, Serie A, Ligue 1 | home, draw, away after 90 minutes | yes |
| NFL | winner | yes |
| Esports: League of Legends (`lol`), Counter-Strike 2 (`cs2`) | match winner | no, The Odds API lists no esports |

Every command covers all sports. Add `--sport nhl`, `soccer`, `nfl`, `lol` or `cs2`
right after `betting` for one.

## Three versions of every prediction

| Version | Uses |
|---|---|
| A | Market odds only |
| B | A plus a stats model. NHL: team rating, recent goals and shots, back-to-backs, starting goalies, skaters. NFL: team and quarterback ratings from final margins, home field, rest days. Soccer: attack and defence ratings from goals and shots on target. Esports: a skill rating per team from maps won and lost |
| C | B plus AI web research (starting goalies, injuries, news) |

B minus A shows what data is worth. C minus B shows what AI research is worth.

## Setup on a Mac

Needs Python 3.11 or newer from https://www.python.org/downloads/. Use your home folder,
because macOS blocks scheduled jobs from Desktop, Documents and Downloads.

```bash
cd ~ && git clone https://github.com/Aleki999/Betting-agents.git && ./Betting-agents/setup_mac.sh
```

It asks for your odds key and an optional Claude API key, downloads past games and starts a daily schedule: grading at
6:10, picks at 10:10, book comparison at 17:10, closing prices every 30 minutes. Jobs
missed while the Mac sleeps run once when it wakes; jobs missed while it is off do not run.
Results are in the app at http://localhost:8765, and in `reports/` and `logs/`. `./stop_mac.sh` removes the schedule.

## Setup elsewhere

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
```

| Needed for | What | Required? |
|---|---|---|
| Kalshi and Polymarket prices, schedules, results | nothing | |
| Canadian sportsbook prices | `ODDS_API_KEY` from https://the-odds-api.com (free plan: 500 credits a month) | recommended |
| Version C | `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart` | optional, costs money per game |

Edit `config.toml`: your books, the soccer leagues to follow, and where to spend odds credits.

Then load past games once (can take 30 minutes or more, safe to stop and repeat):

```bash
betting backfill
```

## Daily use

| Command | When | What it does |
|---|---|---|
| `betting picks` | once a day, before the first game | predicts NHL games in the next 14 hours and the other sports in the next 24, writes one sheet per sport in `reports/` |
| `betting picks --no-research` | instead, to skip version C | same, with no Claude API cost |
| `betting compare` | once a day, and before you bet | lists generous prices at your books, scores each book |
| `betting snapshot` | every 30 minutes | records closing prices of games about to start |
| `betting settle` | every morning | grades finished games |
| `betting report` | any time | shows whether B and C beat A |

A prediction is locked once made. Running `picks` again only adds new games.
`snapshot` uses only free prices (Kalshi and Polymarket), so it costs no credits.

## The app

```bash
betting app
```

then open http://localhost:8765. There is one page per agent: today's picks with a box to check
your own book's price, generous prices, results and the running score. It only shows what the
agents recorded, and only this computer can open it. The Mac setup keeps it running.

## AI research (version C)

Off until you add a Claude API key. It covers NHL and NFL games and stops for the day once
another game could pass US$2, so it can cost up to about US$60 a month. Games over the limit still get versions A and B.
To change that, add to `config.toml`:

```toml
research = ["nhl", "nfl"]   # nhl, soccer, nfl, lol, cs2, or [] for none
research_daily_usd = 2.0
```

See what one game costs, without recording a pick:

```bash
betting try-research               # NHL
betting --sport nfl try-research
```

The limit uses list prices kept in `betting/research.py`. Set a spending limit in the Claude
Console too. Goalies and NFL inactive lists come late, so on a Mac NHL and NFL picks run at
8:40, 11:40, 14:40, 17:40 and 20:40, each for the games in the next three and a half hours. Both sports
share the limit, NHL first, so a full NFL Sunday can use it up before the evening games. To add or change a key later, edit
`ANTHROPIC_API_KEY=` in `.env` and run `./setup_mac.sh` again.

## Schedule

On a Mac, `setup_mac.sh` does this for you. Example schedule for `crontab -e` on Linux, with your own path, on a computer set to Toronto time:

```
0 10 * * *    cd /path/to/Betting-agents && .venv/bin/betting picks
*/30 * * * *  cd /path/to/Betting-agents && .venv/bin/betting snapshot
0 17 * * *    cd /path/to/Betting-agents && .venv/bin/betting compare
0 6 * * *     cd /path/to/Betting-agents && .venv/bin/betting settle
```

Each check of one league costs 2 credits (one per region), and only on days it has games.
With the default `paid_odds` this schedule should use roughly 380 of the free 500 a month.
Each further soccer league adds about 85.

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

This idea was checked on 13,000 past soccer matches. Taking the best price among dozens
of mostly European books beat the closing price by about 4% on average, but the bets
returned between -10% and +9%, so a profit is not proven. One book on its own, such as
bet365, rarely offered such prices and showed no clear edge. No Canadian book was in that data.

Check the price at the book itself before betting: a generous price is often old, a
mistake, or gone within minutes. Books may also limit accounts that win this way.

## Reading the pick sheet

- **57.6%, bet at 1.79+**: the version gives this team a 57.6% chance, and 1.79 is
  the lowest price that still leaves a 3% expected profit. If your book pays less, skip it.
- **Model assumes: expected starters**: goalies guessed from recent starts, right about
  two times in three. If the confirmed starter differs, skip the game.
- **Model assumes: starting quarterbacks**: for the NFL, taken from the nflverse schedule. If someone
  else starts, skip the game.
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

Soccer needs no price download, because its history includes closing odds. Result on
13,203 matches from 2019 to December 2026: closing odds beat the stats model in all five
leagues, and mixing in even 15% of the model made forecasts worse.

NFL history also includes closing odds. Settings were chosen on 2006-2015 only. Result on 2,987
games from 2016 to December 2026: log loss 0.6083 for the market, 0.6251 for the stats model
and 0.6100 for the 70/30 mix, so the market wins and mixing showed no measurable gain. This test
knows who really started at quarterback; before the game the agent uses the expected starter.

Esports prices are downloaded with `betting --sport lol market-history` (or `cs2`), then
`betting --sport lol backtest`. They are Polymarket prices from up to six hours before the start.
Log loss, October 2025 to December 2026, on matches with a price:

| Game | Matches | Coin flip | Stats model | 70% market, 30% model | Market |
|---|---|---|---|---|---|
| League of Legends | 1,888 | 0.6931 | 0.6269 | 0.5465 | 0.5390 |
| Counter-Strike 2 | 7,271 | 0.6931 | 0.6473 | 0.6075 | 0.6038 |

The market wins in both, and betting on the mix would have lost money.

You can pass any NHL CSV with `date,home,away,home_odds,away_odds` in decimal odds.
Version C is never backtested: the AI may already know old results.

## Adding a market

Write one class with the methods in `betting/agents/base.py`. Betting rules,
ledger, grading and reports are shared.

Design: `docs/superpowers/specs/`. Tests: `pytest`.

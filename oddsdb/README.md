# The odds database

Collects sportsbook prices, keeps every change with its time, and archives them for backtests. The goal is $0 a month. It is built and tested, and **switched off**: it has read one real answer per league, from PropLine's free plan, and has not run on its own yet. PropLine is the source. The Odds API is an optional fallback, off unless a config names it. Nothing on the site reads it yet, and no simulator does.

Prices never go in this repo. The repo is public, and the sources' terms bar passing their data on as a dataset. Everything is stored under `~/PlayByPlay/odds` on the Mac Mini, or wherever `PBP_ODDS_HOME` points.

This file covers the pipeline, storage and operations. [SOURCES.md](SOURCES.md) covers where prices may come from, [MARKETS.md](MARKETS.md) every market, and [`feeds/CONTRACT.md`](../feeds/CONTRACT.md) the record the simulators read. Results of backtests stay in `sim/REPORTS.md` and `nba/REPORTS.md`.

## How a price gets in

    adapter or importer -> Look (one game, one moment) -> db.record -> tick, only if something changed
                                                                    -> poll, always

| File | Does |
|---|---|
| `registry.py` | Every market's key and name, and what each source calls it. Site names still come from `feeds/contract.py` |
| `quote.py` | `Look` and `Quote`, all an adapter has to produce |
| `adapters/propline.py` | PropLine, the source a new config names |
| `adapters/the_odds_api.py` | The Odds API, the optional fallback |
| `adapters/common.py` | What the adapters share. A new source is one file like them, plus its names in `registry.py` |
| `db.py` | Tables, `record`, `board(ref, at)` and `last_pregame` |
| `match.py` | Ties games and players to ours, from the site's own files |
| `schedule.py` | When to look and what it costs. `python -m oddsdb.schedule` prints The Odds API's credits and PropLine's requests a day |
| `collect.py` | The service |
| `health.py` | What is wrong right now. Exit code 1 if anything is |
| `aside.py` | PrizePicks' standard NBA lines, for one private sheet. Kept in files of their own and never in the database |
| `archive.py` | Parquet, verification, backup, pruning |
| `importer.py` | Past data from CSV, JSON, Parquet or The Odds API's history |
| `probability.py` | Margins, fair chances, consensus, expected value, fitted distributions |
| `closing.py` | What a bet was worth at the close, below |
| `extract.py` | Each finished day's prices as two plain files, for research |
| `size.py` | Measures bytes and forecasts storage |

## Rules

- **Nothing is overwritten.** Triggers refuse to change a tick, and refuse to delete one until its game's archive is verified.
- **A price holds until the last good poll that asked for it**, not until the last change. `board` gives that time as `checked_at`. No poll means unknown, not unchanged.
- **Gone is recorded.** A selection we asked for and didn't get back is marked gone. A failed request marks nothing.
- **First seen is not opening, and last seen is not closing.** Both are named for what they are. A verified opening or closing price has to come from a source that says so, and would need its own column.
- **No future data.** `board(ref, at)` uses only what had been read by `at`. Use it for every backtest. Two things in it are today's knowledge: the start time and who a name was matched to.
- **No guesses.** An unknown market, book, side or price becomes a row in `issue`. A player is matched only when the name is unique in the two teams, or when the last name is and one first name is the start of the other (Cam for Cameron). Otherwise the prices are kept and the name waits in `match.review`.
- **Computed, not stored:** decimal odds and implied chance (the `observation` view), no-vig chance (`probability.fair_board`, which needs both sides from one look).

## Tables

`source`, `book`, `market`, `raw_market` (a source's name to our market, period and alternate), `event` (ours, by ESPN id), `event_ref` (a source's game), `start_change`, `player`, `player_ref` (a source's name in one game), `selection` (one thing to bet on), `tick` (selection, time, line, price, open or gone, live), `ask` and `poll` (every request), `issue`, `batch` (each imported file with its sha256), `archive`.

Times are UTC seconds, lines are hundredths, prices are American whole numbers. A main market's lines share one selection, so a line move is one tick. Each alternate line is its own selection. Settlement has no table yet; it comes with the backtests in phase 7.

SQLite is enough: one writer, a few GB, no server to run. The archive is read with polars, which the simulators already use, so DuckDB and Postgres add nothing today. DuckDB can open the same Parquet files if we want SQL over them later.

## Closing value

Whether a bet beat the market shows much sooner in the closing prices than in results. `closing.close` compares one player prop bet with every book's last prices. The rules were fixed on 2026-12-27, before any bet was scored:

- Each book's cut is removed. A book at another line is moved to **the line we took** with the stat's shape. The chances are averaged in log odds, without the highest and lowest from five books up. This is the price-only run's method (`pricerun/`).
- `gain` is the expected profit per dollar at the price we took, if that average is right. The cut we paid is in it, so an ordinary bet scores about -6%.
- A bet counts (`ok`) with three or more books and prices read less than 45 minutes before the start. Otherwise `why` says what is missing. Take the share that counts into account: a player whose prices all go away is often one with news.
- An offer taken down before the start isn't a price. Prices from a running game are refused.
- Player props with an over and an under only.

`python -m oddsdb.closing bets.jsonl` scores a list on the Mac, where prices were read about every minute. On GitHub the `prices` branch gives the same shape, 5 to 30 minutes old. On the first evening's 7 games, all 8,992 closing prices that counted scored -6.4% on average against their own close, which is the books' cut, as it should be.

## Storage

    odds.db                                                       last 30 days of ticks, all selections and polls
    archive/league=nba/season=2026/date=2026-12-27/<game>.parquet every tick of a finished game
    archive_polls/...                                             its requests, so freshness survives too
    raw/<date>/                                                   answers as received, 3 days, to debug the parser
    extract/<date>/ticks.parquet, polls.parquet                   each finished day's main full game prices and looks, made by the sheets job
    tracker/prizepicks/nba/<game>.jsonl                           PrizePicks' line changes, kept for good
    history/                                                      PropLine's own past odds, downloaded once (mac/history.py)
    config.json, state.json, logs/

Finished games are written to Parquet, read back, compared row by row, copied to `backup`, and only then leave SQLite. Measured on synthetic games: 27 bytes a tick in SQLite, about 6 in Parquet. zstd 3, 9 and 15 are within 2%, so level 9 is used. As a check on real prices, the 12 versions of `data/props.json` saved from December 25 to 26 were replayed through `db.record`: 60,218 prices over 28 games gave 43,852 ticks, 10 bytes each in Parquet, where the forecast's formula says about 12 for games that small. Every archive matched the database, and 409 of 411 player names matched; the other 2 wait for review. Run `python -m oddsdb.size` for the forecast, and again on real data after the first week.

To move to another drive or computer: stop the service, copy the whole folder, set `PBP_ODDS_HOME`, start it.

## Running it on the Mac

    bash oddsdb/mac/install.sh       sets up a launchd agent; it starts at login, restarts after a crash and keeps the Mac awake

It stays off until `enabled` is true in `config.json` and a key is found for a source the config names. Only the owner of a key should type it.

| Source | Keychain item | Or variable | Preset |
|---|---|---|---|
| `propline` | `playbyplay-propline` | `PROPLINE_API_KEY` | `propline`: 1,000 requests a UTC day, the free plan |
| `the-odds-api` | `playbyplay-odds-api` | `ODDS_API_KEY` | `free`, `lean` (20,000 credits a month), `standard` (100,000), `full` (5,000,000) |

A new `config.json` names PropLine and no fallback. A config without `source` keeps meaning The Odds API. A key for a source the config doesn't name is never looked for. Don't use The Odds API's `free` preset while `sim/prices.py` spends the free credits.

### PropLine's day

One request brings every game of a league with every market group. At the target frequencies (each minute in the last hour, 5 minutes to 6 hours, 15 minutes to a day, then hourly) the usual calendar needs at most 287 requests a day for the NFL and 360 for the NBA, 647 together, and 25 each for the two light leagues. That is under the 950 left after a reserve of 50. The count is ours or the server's, whichever leaves less. When it runs short, gaps widen, furthest games first. At the reserve it stops until 00:00 UTC. A `Retry-After` from the server is obeyed.

### Light leagues: NHL and men's college basketball

`light` leagues are read once an hour, plus once in the last ten minutes before each start, about 25 to 35 requests a day each. They only get what the NFL's and NBA's plan for the day, with games our own schedule knows and PropLine has not listed yet, and the site's own updater (`others`, 180 a day) leave. When that is short their hourly looks spread out, then stop, and last looks go on while anything is left. The NFL's and NBA's looks are the same with or without them. Played through with the real schedules, both leagues run in full on most days, get 8 and 15 looks on January 17, and none on January 3.

Games are matched to the site's, colleges also without their nickname. The site has no rosters for these leagues, so player names are kept as the books write them, wait for nobody, and can be matched later. Unmatched games there raise no alarm either. The market names were checked on a real answer of 2026-12-29.

### The first real answer

2026-12-26, 21:21 UTC, both leagues at once: 219,297 prices for 35 games from all nine books. 218,700 were saved, 194 became issues, and the rest were suspended, outdated or listed twice. All 35 games matched, and 579 of 687 names. None of the two-way markets paid back more than it took, which a wrong side or line would cause. Reading the same answer again changed nothing. In Parquet it takes 5 bytes a price.

The NFL answer was 2.8 MB on the wire and the NBA's 1.8 MB, so the busiest day comes to about 1.5 GB of the free 5 GB. Unpacked they are 66 and 43 MB. The books' prices were 15 seconds to 2 minutes old.

### Fallback

Set `"fallback": "the-odds-api"` to have it run while PropLine has been failing for 15 minutes, has spent its day, or has no key. It stops when PropLine works again. It uses the `free` preset unless `fallback_preset` says otherwise. It is null in a new config.

| Setting | Meaning |
|---|---|
| `source`, `fallback`, `fallback_preset` | Where from |
| `enabled`, `preset`, `groups`, `books` | What to collect |
| `aside` | Pick'em apps to ask for in the same request, a league at a time. `{}` turns it off |
| `backup` | A folder on another drive. Without it there is no backup |
| `volume` | Set it when the database is on an external drive. The service then waits when that drive is missing |
| `site`, `site_url` | Where the schedule and rosters come from |
| `keep_days`, `raw_days`, `min_free_gb`, `rate`, `notify` | Limits |

    python -m oddsdb.health                what is wrong
    python -m oddsdb.archive check         hash every archived file again
    python -m oddsdb.archive restore-check open the newest backup and check it

### Nightly copy to Google Drive

`mac/start-backup.sh` installs `mac/backup.py` as its own nightly job on the collecting Mac. It only reads this folder and doesn't use the `backup` setting above. It sends the archive files once, a compressed database copy without the prices those files hold, and a dated copy of `tracker/`, the sheets and `config.json`. How it went is in `~/Public/odds-status/backup.json`, and a failure shows a Mac notification. The file's header says how to restore.

`mac/start-history.sh` installs `mac/history.py`, which downloads PropLine's own past odds while the paid plan gives 180 days of them: graded player props with first and last lines, and every price change before each game. They go in `history/` under this folder and to Google Drive, never in the repo or on the site: PropLine lets us keep them for our own use and forbids passing them on. Its made-up rows marked "(Watermark)" have to be left out before any analysis. How it went is in `~/Public/odds-status/history.json`.

## Current prices for the website

`publish.py` gives the site each book's current spread, total, moneyline and main player lines for the games in the simulator. `.github/workflows/player-prices.yml` runs it on GitHub, so it works without the Mac. It asks PropLine once per league every 5 minutes when a game starts within 3 hours, every 15 within 6, and every 30 otherwise. It asks for main lines only (`line_type=main`); the Mac keeps asking for everything. When the day's requests are running ahead of the clock, the 5 minutes become 15.

- `day.py` keeps each line's day from the same reads: `day/<league>/<ESPN id>.json` on that branch has a point each time the middle of the books moved, up to 3 days after the start. It names no book and holds no price, and a line with fewer than 3 books is a gap. Replayed on 29 games of December 26 to 28, the files were 1 to 8 KB and the last point was the last read's middle for 1,681 of 1,693 props (the rest held back a change that came from a book leaving or joining).
- `closes.py` keeps where every line stood in the last 45 minutes before the start: `close/<league>/<ESPN id>.json` on that branch, for 60 days, so a bet can be graded against the close. It averages the books as `closing.py` does, at least 3 of them, and names none.
- The files go to the `prices` branch, `nfl/<ESPN id>.json` and `nba/<ESPN id>.json`. That branch holds one commit and is replaced every time: no history, no alternates, and nothing on main. The format is at the top of `publish.py`.
- It uses the same PropLine account as the Mac, from the repository secret `PROPLINE_API_KEY`, and stops for the day with 20 requests left. With 200 or fewer it reads every 30 minutes at most, and again just after the count resets at 00:00 UTC. `usage.json` on the branch says how many are left, for the run watcher. The collector keeps 50 back and spreads what is left over the day, so it slows down a little when both are busy.
- A game leaves when it starts. A name that fits no player, or more than one, is left out.
- If a league gets no prices for an hour, or the key is missing, the run ends red and the run watcher opens its alert. The next start tries again.
- To stop it, set the repository variable `PLAYER_PRICES` to `false`.

## Known limits

- The Odds API's adapter has only seen made-up answers. PropLine's has read one real answer per league, so nothing is known yet about gaps, outages or how often prices really change.
- Fanatics' defensive interception prices don't say what they are for, so they are left as issues.
- Players missing from the site's rosters and the simulator's NFL games stay unmatched, with their prices kept, and are tried again whenever those files change. Team defenses and "no scorer" have no player and aren't counted as waiting.
- PropLine's theScore prices are its Ontario book's.
- NHL and college player names are not tied to players yet, so one player can appear under two spellings.
- N+ rungs are stored as overs at N-0.5. Sacks come in halves, so their rungs are left as issues.
- PropLine says it has no uptime promise.
- The installer passed a syntax check but has not run on a Mac.
- A starting agent needs the user to be logged in. After a power cut that means automatic login, or logging in once.
- Games from past seasons aren't in the site's schedule. Give the importer `--games` and `--players` files for them.
- Imports without a real time are refused, including files that only say "closing".

## Removing the margin

`python -m oddsdb.probability`, on 46,412 finished NBA props from 453 games this season (last DraftKings line ESPN showed, not proven closing): multiplicative, power and Shin can't be told apart. Log loss is 0.68658, 0.68653 and 0.68653, and the ranges of the gaps include zero, also for the 1,830 lopsided props. Two-way markets use multiplicative, the simplest. First touchdowns keep power (`firsttd/`), where there are many outcomes. Overs came in 48.3% of the time against a fair 49.5%, before any test for luck.

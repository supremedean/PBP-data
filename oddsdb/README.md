# The odds database

Collects sportsbook prices, keeps every change with its time, and archives them for backtests. It is built and tested, and **switched off**: it needs a paid plan with The Odds API, which Dean hasn't chosen. Nothing on the site reads it yet, and no simulator does.

Prices never go in this repo. The repo is public, and the source's terms bar offering its data as a feed or as files. Everything is stored under `~/PlayByPlay/odds` on the Mac Mini, or wherever `PBP_ODDS_HOME` points.

This file covers the pipeline, storage and operations. [SOURCES.md](SOURCES.md) covers where prices may come from, [MARKETS.md](MARKETS.md) every market, and [`feeds/CONTRACT.md`](../feeds/CONTRACT.md) the record the simulators read. Results of backtests stay in `sim/REPORTS.md` and `nba/REPORTS.md`.

## How a price gets in

    adapter or importer -> Look (one game, one moment) -> db.record -> tick, only if something changed
                                                                    -> poll, always

| File | Does |
|---|---|
| `registry.py` | Every market's key and name, and what each source calls it. Site names still come from `feeds/contract.py` |
| `quote.py` | `Look` and `Quote`, all an adapter has to produce |
| `adapters/the_odds_api.py` | The one source so far. A new source is one file like it, plus its names in `registry.py` |
| `db.py` | Tables, `record`, `board(ref, at)` and `last_pregame` |
| `match.py` | Ties games and players to ours, from the site's own files |
| `schedule.py` | When to look and what it costs. `python -m oddsdb.schedule` prints the credits |
| `collect.py` | The service |
| `health.py` | What is wrong right now. Exit code 1 if anything is |
| `archive.py` | Parquet, verification, backup, pruning |
| `importer.py` | Past data from CSV, JSON, Parquet or The Odds API's history |
| `probability.py` | Margins, fair chances, consensus, expected value, fitted distributions |
| `size.py` | Measures bytes and forecasts storage |

## Rules

- **Nothing is overwritten.** Triggers refuse to change a tick, and refuse to delete one until its game's archive is verified.
- **A price holds until the last good poll that asked for it**, not until the last change. `board` gives that time as `checked_at`. No poll means unknown, not unchanged.
- **Gone is recorded.** A selection we asked for and didn't get back is marked gone. A failed request marks nothing.
- **First seen is not opening, and last seen is not closing.** Both are named for what they are. A verified opening or closing price has to come from a source that says so, and would need its own column.
- **No future data.** `board(ref, at)` uses only what had been read by `at`. Use it for every backtest. Two things in it are today's knowledge: the start time and who a name was matched to.
- **No guesses.** An unknown market, book, side or price becomes a row in `issue`. A player is matched only when the name is unique in the two teams. Otherwise the prices are kept and the name waits in `match.review`.
- **Computed, not stored:** decimal odds and implied chance (the `observation` view), no-vig chance (`probability.fair_board`, which needs both sides from one look).

## Tables

`source`, `book`, `market`, `raw_market` (a source's name to our market, period and alternate), `event` (ours, by ESPN id), `event_ref` (a source's game), `start_change`, `player`, `player_ref` (a source's name in one game), `selection` (one thing to bet on), `tick` (selection, time, line, price, open or gone, live), `ask` and `poll` (every request), `issue`, `batch` (each imported file with its sha256), `archive`.

Times are UTC seconds, lines are hundredths, prices are American whole numbers. A main market's lines share one selection, so a line move is one tick. Each alternate line is its own selection. Settlement has no table yet; it comes with the backtests in phase 7.

SQLite is enough: one writer, a few GB, no server to run. The archive is read with polars, which the simulators already use, so DuckDB and Postgres add nothing today. DuckDB can open the same Parquet files if we want SQL over them later.

## Storage

    odds.db                                                       last 30 days of ticks, all selections and polls
    archive/league=nba/season=2026/date=2026-12-27/<game>.parquet every tick of a finished game
    archive_polls/...                                             its requests, so freshness survives too
    raw/<date>/                                                   answers as received, 3 days, to debug the parser
    config.json, state.json, logs/

Finished games are written to Parquet, read back, compared row by row, copied to `backup`, and only then leave SQLite. Measured on synthetic games: 27 bytes a tick in SQLite, about 6 in Parquet. zstd 3, 9 and 15 are within 2%, so level 9 is used. As a check on real prices, the 12 versions of `data/props.json` saved from December 25 to 26 were replayed through `db.record`: 60,218 prices over 28 games gave 43,852 ticks, 10 bytes each in Parquet, where the forecast's formula says about 12 for games that small. Every archive matched the database, and 409 of 411 player names matched; the other 2 wait for review. Run `python -m oddsdb.size` for the forecast, and again on real data after the first week.

To move to another drive or computer: stop the service, copy the whole folder, set `PBP_ODDS_HOME`, start it.

## Running it on the Mac

    bash oddsdb/mac/install.sh       sets up a launchd agent; it starts at login, restarts after a crash and keeps the Mac awake

It stays off until `enabled` is true in `config.json` and the key is in the Keychain. Only the owner of the key should type it. Presets: `lean` fits 20,000 credits a month, `standard` 100,000, `full` 5,000,000. Don't use `free` while `sim/prices.py` spends the free credits.

| Setting | Meaning |
|---|---|
| `enabled`, `preset`, `groups`, `books` | What to collect |
| `backup` | A folder on another drive. Without it there is no backup |
| `volume` | Set it when the database is on an external drive. The service then waits when that drive is missing |
| `site`, `site_url` | Where the schedule and rosters come from |
| `keep_days`, `raw_days`, `min_free_gb`, `rate`, `notify` | Limits |

    python -m oddsdb.health                what is wrong
    python -m oddsdb.archive check         hash every archived file again
    python -m oddsdb.archive restore-check open the newest backup and check it

## Known limits

- No real answer from the service has been read yet. The adapter follows its documentation and has only seen made-up answers.
- The installer passed a syntax check but has not run on a Mac.
- A starting agent needs the user to be logged in. After a power cut that means automatic login, or logging in once.
- Games from past seasons aren't in the site's schedule. Give the importer `--games` and `--players` files for them.
- Imports without a real time are refused, including files that only say "closing".

## Removing the margin

`python -m oddsdb.probability`, on 46,412 finished NBA props from 453 games this season (last DraftKings line ESPN showed, not proven closing): multiplicative, power and Shin can't be told apart. Log loss is 0.68658, 0.68653 and 0.68653, and the ranges of the gaps include zero, also for the 1,830 lopsided props. Two-way markets use multiplicative, the simplest. First touchdowns keep power (`firsttd/`), where there are many outcomes. Overs came in 48.3% of the time against a fair 49.5%, before any test for luck.

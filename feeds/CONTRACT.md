# Shared odds contract, `quote/1` (draft)

For the simulators and anything else that reads a price. Code and checks: `contract.py`. Made-up examples: `tests/fixtures.json`. Readers for the saved files are in `saved.py`. Both simulators read their prop lines through them.

A record is **one book's one market for one subject, as read at one moment**. It holds only what the book offered. Model outputs stay in the
simulators' own files and join on `(sport, event.id, subject.id, market, period, outcomes[].line)`.

| Field | Meaning |
|---|---|
| `schema`, `sport` | `quote/1`; `nfl` or `nba` |
| `event` | `id` (ESPN event id, the key both sports share), `ids` (other sources' ids, such as `odds_api`, `nflverse`), `home`, `away` (ESPN short names), `start_utc` |
| `subject` | `type` (`player`, `team`, `game`), `id` (ESPN athlete or team id), `ids` (such as `gsis` for the NFL), `name`, `team`, `match` (`id`, `name+team`, `unmatched`) |
| `market`, `name`, `raw_key`, `alternate` | Our key (`PASSY`, `PTS`, `SPREAD`), the DraftKings-style display name, the source's own key or label untouched, and whether it is an alternate line |
| `period` | `game` (with overtime), `1H`, `2H`, `1Q` to `4Q`. Play-by-play quarter labels stay as they are elsewhere |
| `settlement` | `includes_overtime`, `push`, `void` (when a player bet is refunded, else null). This is how the site grades it, not the book's full rules |
| `book` | `draftkings`, `fanduel`, ...; `nflverse` when the line is nflverse's |
| `open_line` | The opening line, else null |
| `outcomes` | `[{side, line, price}]`. Sides: `over`/`under`, `home`/`away`, `yes`/`no`. `line` in the market's own unit (yards, points, catches), null when the market has none. A home spread of -3.5 means home gives 3.5 |
| `source` | `espn`, `the-odds-api`, `nflverse`, `propline` |
| `source_updated_utc`, `retrieved_utc` | When the source says it changed (null if it doesn't say) and when we read it |
| `snapshot` | Id of the read this came from. A game file records the one it used |
| `flags` | `after_start`, `stale`, `one_sided`, `sides_inferred`, `unmatched`, `closing_unproven`, `no_read_time`, `synthetic` |

Rules:
- Missing is `null` or no record. Never 0, never an assumed -110 or even chance.
- A line without prices is a line. A price has a valid American number. A model number is neither and is never stored here.
- `fair()` gives the book's chance with its cut removed only for two priced, complementary sides of one record at one line.
- `usable(record, as_of)` is the gate for a pregame run: read by then, before the start, matched, and no older than 6 hours (90 minutes inside the last 2 hours).
- A name match must be unique within the two teams, or the record is `unmatched`.
- DraftKings prop prices bought from `the-odds-api` (`sim/prices.py`) go into the NFL game files as `line.price`, `[over, under]`, at Dean's choice of 2026-12-26. Don't publish more of that source's data than that without asking him.

## Current prices from many books (the `prices` branch)

`oddsdb/publish.py` writes one file per coming game, `nfl/<ESPN id>.json` or `nba/<ESPN id>.json`, to the `prices` branch. The site reads it
from raw.githubusercontent.com. **This file, `v: 1`, is the one format for current prices from more than one book.** `quote/1` is how code
reads it: `saved.books()` turns a file into records. Don't write a second file of current prices, or a second collector.

    {"v": 1, "at": read time, "kickoff": ..., "books": {key: name},
     "game":    {"SPREAD": [[book, home line, home price, away price]], "TOTAL": [[book, line, over, under]], "ML": [[book, null, home, away]]},
     "players": {player id: {market: [[book, line, over, under]]}}}

- One row per book, its main line only. No alternates, history or opening lines. `players` and `game` are the full game.
- `q1`, when present, is `{player id: {market: [[book, line, over, under]]}}`: first quarter player lines from the nine books, under the full game's market names. It is apart from `players` so a quarter's line is never read as the game's.
- Player ids are the ones in the simulator's game file: gsis for the NFL, ESPN athlete id for the NBA.
- The first price of a row is over, yes or home; the second is under, no or away. Either can be null.
- A yes-only market such as `FIRST_TD`, `FIRST_BASKET` or `DOUBLE_DOUBLE` has a null line, and its yes price stands where the over's does. Anytime TD is line 0.5.
- Where a book lists two main lines, the file keeps the one whose two prices are most alike. Books can differ in line, so fair chance, consensus and best price only combine rows at the same line.
- `players` can be empty and any market can be missing. A name that doesn't match a player is left out.
- theScore Bet's prices are its Ontario book's.
- Opening and closing prices stay out of this file. The odds history thread supplies them from its archive.
- `at` is when we asked, not when a book last moved its price. A file stays up if a later read fails, so check `at` before calling a price current.
- `more`, when present, holds books shown beside the rest and never counted with them: `{books, pick_apps, game, players}`, with rows shaped like the main ones. `books` in it are exchanges and smaller sportsbooks. `pick_apps` sell picks, so their line is real but their prices are null, except Underdog's, which includes its payout multiplier. Best price, consensus, fair chance and the models must not read `more`. Kalshi is left out: its terms bar storing its data.
- `agree`, when present, is `{player id: {market: [state, line, same, of, book]}}` for the nine books, only where at least 3 show a line: `state` is "agree", "one" (one book off, named in `book`) or "split" (two or more off, or fewer than 3 books at the usual line, such as two against two). Yes-only markets (TD, first TD, first basket, double-double) are left out; `line` the line most use, `same` the books at it, `of` the books with a line.
- `stale`, when present, is `{player id: {market: [[book, side, since]]}}`, NBA only: that book was unchanged while most others moved, first seen at `since`, and has not moved since, and `side` ("over" or "under") is the one it is still behind on. Say "hasn't moved yet in our feed", never that it is wrong. Rule and test in `oddsdb/stale.py`.
- `links` is `{book: url}`, the book's page for the game. `slips` is `{"players": {id: {stat: {book: [over, under]}}}, "game": {stat: {book: [first, second]}}}`: links that put that pick, at the row's line, on the bet slip (FanDuel and DraftKings). Either can be missing for any book. They are only ever https addresses on the book's own site.
- A game's file leaves when the game starts. A missing file doesn't mean the books took the game down: PropLine drops a team's next game while that team is playing.

`day/<league>/<ESPN id>.json` on the same branch is for a chart of each line's day: `{v, kickoff, from, game: {stat: [point]}, players: {id: {stat: [point]}}}`, a point being
`[minutes since from, line, chance of the over in percent]`, the home team's chance for a spread or moneyline. It holds until the next point; two nulls are a gap. Player ids and
stat names are those of the price files. It is the middle of the books, never one book. Format and rules: `oddsdb/day.py`.

`close/<league>/<ESPN id>.json` on the same branch is where each line stood just before the start, for grading a bet against the close. It is written from 45 minutes before the start on and kept 60 days:
`{v, rules, kickoff, game: {stat: {early, lines: [[line, chance, books]]}}, players: {id: {stat: [line, chance, mean, books, early]}}, yes: {id: {stat: [chance, books, early]}}, shapes: {stat: [a, b]}}`.
`chance` is the percent for the over or the home team without the books' cut, pushes left out; `early` is minutes before the start. `mean` and the stat's shape price any other line: a negative
binomial with variance `a * mean + b * mean^2`, never under `mean * 1.0001`. In `yes` the cut is still in, so those only compare price with price. An average of several books, never one. Rules: `oddsdb/closes.py`.

## Who changes what

| Part | Owner thread |
|---|---|
| Collector, its database and archive, history, opening and closing prices, `oddsdb/publish.py` and its workflow, the PropLine request budget, source names in `oddsdb/registry.py` | Odds history |
| This contract, `feeds/`, what the `prices` file means, market names shown on the site, the rules for fair chance, consensus and freshness of current prices, `sim/prices.py` | Shared odds and pricing |
| What a model does with a price (`pricerun/`, the simulators) | NFL and NBA simulator threads |
| How a price looks on a page | Site design |

Changing the `prices` file:
- A new book, stat or field keeps `v: 1`. Readers must ignore keys, markets and extra row entries they don't know. Tell the shared odds thread.
- A market key in `feeds/contract.py` is stored in the collector's database and archive, so ask the odds history thread before renaming one. Display names can change freely. Book names live in `oddsdb/registry.py`, which is theirs.
- Renaming or removing something, or changing what it means, raises `v`. Both odds threads agree first, and `sim-page.js`, `pricerun/` and `saved.books()` change in the same release.
- `feeds/tests/test_board.py` feeds the publisher a made-up read and checks what comes out, so an unagreed change fails.

Fair chance is `contract.fair()` (multiplicative). `oddsdb/probability.py` has the measured comparison and `consensus()`; use those rather than writing another.

## Readers for what we already save (`saved.py`)

| Function | Reads | Gives |
|---|---|---|
| `current(props, games)` | `data/props.json` | The lines and prices on the board now, with alternate "N or more" prices |
| `history(props, games)` | `data/props.json` | Every saved move of each prop |
| `books(espn, sport, file, games, players)` | a `prices` branch file | Every book's current main lines and prices |
| `game_lines(games)` | `data/schedule.js` | Spread, total and moneyline of games still to be played |
| `kept(week, games)` | `data/sim/lines/*.json` | ESPN opening, seen and last lines (no prices) |
| `nfl_lines(records, players, abbr, at)` | records | What `book_lines` in `sim/export` returns |
| `nba_board(records)` | records | What `board` in `nba/feed.py` returns |

`tests/test_parity.py` compares the last two with today's readers on the real saved files, so no number changes when a simulator switches.

What the saved files can't tell, so the records don't either:
- `current` takes `retrieved_utc` from `props.json`'s `read`, the last time the update job read that game's lines. A game it could not read
  keeps its older time. `history` keeps the time a line and price first appeared, so use `current` to judge freshness.
- `schedule.js` keeps no read time for game lines (`no_read_time`), so they never pass `usable()`.
- `raw_key` is our stat key, because ESPN's own market label isn't saved.

## Moving the simulators over

1. Readers and parity test: done, above. No requests, nothing published.
2. Each simulator switches its own reader. No projection math changes. Done for prop lines (`book_lines` in `sim/export`, `board` in `nba/feed.py`). Still to do: `parse_odds` in `picks`.
3. Current prices from many books read through `books()`. `sim-page.js` and `pricerun/` read the file directly, which the rules above keep safe.
4. `firsttd/odds.py` reads the same Odds API key with no credit cap. Keep it off until it shares the budget in `sim/prices.py`.

# Saved picks

Every prediction with a bet behind it, saved before the game starts and graded after. `picks/save.py` writes the picks on each scheduled run, `picks/grade.py` adds results every morning, and `picks/refit.py` decides whether a new correction is better.

| File in `data/picks/<nfl or nba>/` | Contents |
|---|---|
| `<season>-wk<week>/<game>.json` | One game's picks, one per line |
| `days/<date>.json` | The day's ten biggest edges, by Eastern date. The Best plays page shows this file |
| `results/<season>-wk<week>.csv` | One row per graded pick with everything about it. This is the table to open in a spreadsheet |
| `locks.jsonl` | A fingerprint of each game's picks when they were graded. Grading stops if a file no longer matches |
| `record.json` | Totals for the Track record page, from live picks only |
| `edges/live.json`, `edges/replay-*.json` | Bets by the size of the edge, live and replayed ("Results by edge" below) |
| `tape.json` | Every graded daily top 10 pick in the order it was played, for the Record page's season tape (`tape-page.js`). Live picks only, no voids. `picks` has rows of `columns`; `price` and `returned` are null for a pick saved without a price, which counts in the record and not in units |
| `versions.jsonl` | Every version of the correction (`priced` is the pair for the props the book reprices), and every comparison between two of them |

## Rules

- **Locked at kickoff.** Each run before the game rewrites its file, so the last run before kickoff is the official pick. After kickoff nothing writes to it.
- **One bad game stops nothing else.** The other games and the daily lists are still saved, and the simulator still publishes. A list keeps the places of a game it could not read. The run ends in red if a game or list is still not saved by then, and the run watcher reports it.
- **First published.** `first` keeps the first line, our chance and the prices from the first time each bet was published. It is never replaced.
- **The day's ten.** One prop per player, by how far the simulator on its own is from the book. A pick stays, with its rank, once its game starts. Later runs only fill the other places, so a day never has more than ten.
- **Props the book reprices are left off.** On catches, passing touchdowns and interceptions the book often changes the price instead of the line, so without prices they can look like edges when they aren't. They are still saved and graded, but get no place on a list, even when they have a price, until `RANK_WITH_PRICES` in `sim/priced.py` is switched on. In force from the first run after 2026-12-26 04:00 UTC; picks locked before that keep their places.
- **A game's top props** (`rank`) follow the same rule, up to ten.
- **Missing prices stay null.** ESPN has no NFL prop prices. Those come from The Odds API (`sim/prices.py`), for as many props as the free credits allow and only for the exact line of the pick. `props_at` in the header says when they were read. `book` is null without a price.
- **NFL prices don't choose picks yet.** `side`, `gap` and `rank` count every NFL line as even, with or without a price, and `days` holds 0.5 as `book`. So a pick's own `book` can be above its `sim`.
- **`waiting`** (NBA, since 2026-12-31) is `{player id: ["report", "own", "teammate"]}`, the players whose numbers still waited on news when this was saved, as in the game file (`sim/export/FORMAT.md`). `{}` means none did. Without the key the file is older.
- **`how`** is `live`, or `rebuilt` for games that started before this existed. Their numbers come from the last file published before kickoff. They have no ranks and no game prices, because neither was saved. Replayed games are never stored here.

## Columns of a pick

| Column | Meaning |
|---|---|
| `id` | `prop|player|stat`, `spread`, `total`, `winner`, `first_td|player`, or for the NBA `first_basket|player` and `double_double|player` |
| `side`, `line` | The bet: over, under, home, away or yes. A spread's line belongs to the picked team |
| `price`, `other` | American odds for the picked side and for the other side |
| `sim` | The simulator's own chance of the picked side, pushes left out |
| `win`, `lose` | Corrected chances. What is missing from 1 is a push. The simulator has no correction for games and first touchdowns, so there they are its own |
| `book` | The book's chance of the picked side with its cut removed |
| `mean`, `own` | Projection after and before the correction. For spreads and winners it is the home margin |
| `p_play` | Chance that he plays, or that he starts for `first_basket`. All of a player's chances assume he does |
| `open` | The book's opening line |
| `rank` | Place in the game's top ten |
| `model` | First touchdown only: the chance from the first touchdown model |
| `first` | `[when, line, chance of over, home or yes, its price, the other side's price, the side we picked then]`. A spread's line is the home team's |

`model` in the header names the code commit, the fingerprint of the fitted settings and the correction used, which is enough to rebuild that version.

## Results

`result` is won, lost, push or void. A player who didn't play is void, and so is a first basket bet on one who didn't start. `returned` is what a $1 bet won or lost, blank without a price. `close` is the last line seen before kickoff (NFL), or the line of the last run (NBA).
`moved` is 1 when the line went the way we leaned when we first published the bet, -1 when it went the other way. `projection` holds the first touchdown model's chance on `first_td` rows.
Rows are only added. When a league corrects a stat, a new row with the same `game` and `id` follows, marked `correction`, and the last one counts. The NFL is checked again for 8 days and the NBA for 3.

Every range treats a game as one piece of evidence, because bets on the same game win and lose together.

## Results by edge

`picks/buckets.py` writes one file of bets for each source, all in one format, so the Track record page can cut them by edge, stat, side and date. A live file and a replay are never added together, and no game is in both.

- `games` is a list of [Eastern day, game] and `stats` a list of names (`spread`, `total` and `winner` for games). `bets` has rows of `columns`: `game` and `stat` are places in those lists, `second` is 1 when the pick is the under or the away side,
  `edge` is in points, `won` is 1, 0 or null for a push, `returned` is the profit on a bet of 1, and `price` is the American odds of the pick.
- **The edge** is the simulator's own chance (`sim`) minus the chance the price needs to break even, with the book's cut left in. The pulled chance the Board uses gives far smaller edges. Every pick is there, also those with an edge below zero.
- `priced: false` means there were no prices. The edge is then only the distance from an even chance, and `returned` and `price` are null, so show the win rate and never units.
- `tuned` is the stretch of games the simulator's settings were chosen on. A replay of those is flattered.
- `unpriced` in a live file counts picks without a price, which are left out. Voids are left out too, and so are first touchdowns, first baskets and double-doubles.

| File | Games | Against |
|---|---|---|
| `live.json` | Saved before the start, from 25 December 2026. Written with every grading | The price saved with the pick |
| NFL `replay-games.json` | 2021 to 24 December 2026, 1,000 sims each | Closing prices from nflverse. Few edges are big, because the simulator is aimed at the closing line |
| NFL `replay-props.json` | 2026 season to week 16 | The last line before the start. There are no past prices. Catches, passing touchdowns and interceptions are left out, because the book moves their price |
| NBA `replay-games.json` | Every second game from 2023-24 to 23 December 2026, 3,000 sims each | One book's closing prices from ESPN, mostly DraftKings |
| NBA `replay-props.json` | 2026-27 season to 23 December | DraftKings' last listed line and price. The replay knew who sat out, which flatters it |

A replay is made by hand (the commands are at the top of the file) from today's simulator, so it isn't what we would have said then. A small bucket says little: show the number of bets with each one, and a range that counts a game as one piece of evidence.

## Weekly refit

After each finished week a new correction is fitted and then waits. It is compared with the one in use only on games that finished later, and takes over when it is better by more than luck (2.5 standard errors, because it is looked at up to four times). After four weeks it is dropped and a new one starts.
To go back, copy the old numbers from `versions.jsonl` into `sim/params/trust.json` or `nba/params/trust.json`. Each pick's `model` names the code commit, so older code can be brought back with git. Only the correction is refitted; the rest of the model changes by hand.

## How many picks are enough

Measured on this season's 15,184 replayed NFL props, where bets on one game move together. To tell an edge from luck four times out of five:

| List | Edge of 3 points | 5 points | 8 points |
|---|---|---|---|
| Daily top 10 | 3,000 | 1,100 | 420 |
| Each game's top props | 2,900 | 1,000 | 400 |
| All props | 4,500 | 1,600 | 630 |

An edge is the win rate above what the price needs. Beating the usual -110 needs 52.4%.

## Size

About 30 KB a game for the NFL and 45 KB for the NBA, measured on the first games: 9 MB and 60 MB of files a season.

# Saved picks

Every prediction with a bet behind it, saved before the game starts and graded after. `picks/save.py` writes the picks on each scheduled run, `picks/grade.py` adds results every morning, and `picks/refit.py` decides whether a new correction is better.

| File in `data/picks/<nfl or nba>/` | Contents |
|---|---|
| `<season>-wk<week>/<game>.json` | One game's picks, one per line |
| `days/<date>.json` | The day's ten biggest edges, by Eastern date. The Best plays page shows this file |
| `results/<season>-wk<week>.csv` | One row per graded pick with everything about it. This is the table to open in a spreadsheet |
| `locks.jsonl` | A fingerprint of each game's picks when they were graded. Grading stops if a file no longer matches |
| `record.json` | Totals for the Track record page, from live picks only |
| `versions.jsonl` | Every version of the correction (`priced` is the pair for the props the book reprices), and every comparison between two of them |

## Rules

- **Locked at kickoff.** Each run before the game rewrites its file, so the last run before kickoff is the official pick. After kickoff nothing writes to it.
- **First published.** `first` keeps the first line, our chance and the prices from the first time each bet was published. It is never replaced.
- **The day's ten.** One prop per player, by how far the simulator on its own is from the book. A pick stays, with its rank, once its game starts. Later runs only fill the other places, so a day never has more than ten.
- **Props the book reprices are left off.** On catches, passing touchdowns and interceptions the book often changes the price instead of the line, so without prices they can look like edges when they aren't. They are still saved and graded, but get no place on a list, even when they have a price, until `RANK_WITH_PRICES` in `sim/priced.py` is switched on. In force from the first run after 2026-12-26 04:00 UTC; picks locked before that keep their places.
- **A game's top props** (`rank`) follow the same rule, up to ten.
- **Missing prices stay null.** ESPN has no NFL prop prices. Those come from The Odds API (`sim/prices.py`), for as many props as the free credits allow and only for the exact line of the pick. `props_at` in the header says when they were read. `book` is null without a price.
- **NFL prices don't choose picks yet.** `side`, `gap` and `rank` count every NFL line as even, with or without a price, and `days` holds 0.5 as `book`. So a pick's own `book` can be above its `sim`.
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

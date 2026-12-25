# Saved picks

Every prediction with a bet behind it, saved before the game starts and graded after. `picks/save.py` writes the picks on each scheduled run.

| File in `data/picks/<nfl or nba>/` | Contents |
|---|---|
| `<season>-wk<week>/<game>.json` | One game's picks, one per line |
| `days/<date>.json` | The day's ten biggest edges, by Eastern date. The Best plays page shows this file |

## Rules

- **Locked at kickoff.** Each run before the game rewrites its file, so the last run before kickoff is the official pick. After kickoff nothing writes to it.
- **First published.** `first` keeps the first line, our chance and the prices from the first time each bet was published. It is never replaced.
- **The day's ten.** One prop per player, by how far the simulator on its own is from the book. A pick stays, with its rank, once its game starts. Later runs only fill the other places, so a day never has more than ten.
- **A game's top props** (`rank`) follow the same rule, up to ten.
- **Missing prices stay null.** The free feed has no NFL prop prices. `book` is null then too. Only in `days`, where the list needs a number to rank by, `book` is 0.5 for a line without prices.
- **`how`** is `live`, or `rebuilt` for games that started before this existed. Their numbers come from the last file published before kickoff. They have no ranks and no game prices, because neither was saved. Replayed games are never stored here.

## Columns of a pick

| Column | Meaning |
|---|---|
| `id` | `prop|player|stat`, `spread`, `total`, `winner` or `first_td|player` |
| `side`, `line` | The bet: over, under, home, away or yes. A spread's line belongs to the picked team |
| `price`, `other` | American odds for the picked side and for the other side |
| `sim` | The simulator's own chance of the picked side, pushes left out |
| `win`, `lose` | Corrected chances. What is missing from 1 is a push. The simulator has no correction for games and first touchdowns, so there they are its own |
| `book` | The book's chance of the picked side with its cut removed |
| `mean`, `own` | Projection after and before the correction. For spreads and winners it is the home margin |
| `p_play` | Chance that he plays. All of a player's chances assume he does |
| `open` | The book's opening line |
| `rank` | Place in the game's top ten |
| `model` | First touchdown only: the chance from the first touchdown model |
| `first` | `[when, line, chance of the first side, its price, the other side's price]`. The first side is over, home or yes, and a spread's line is the home team's |

`model` in the header names the code commit, the fingerprint of the fitted settings and the correction used, which is enough to rebuild that version.

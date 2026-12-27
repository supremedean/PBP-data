# Model reports

When a game is over, `reports/build.py` compares it with our last run before the game. The Simulator's Report and Box score tabs show the result.

- **Files:** `data/sim/reports/<game>.json` and `data/sim-nba/reports/<game>.json`, plus an `index.json` in each folder with one row per game (`final`, `headline`, `source`, `file`), newest first.
- **Inputs:** the game's projection file, its saved picks and ESPN's box score. A report never changes the first two, and it refuses a pair that isn't from the same run before the game.
- **When:** `game-reports.yml` looks four times an hour, and `watch-runs.yml` starts it too. A game still being played is left for the next look.
- **Wording:** short sentences with one idea each and real numbers. The report uses our average score everywhere, and so does the list of games, so the margin and total always match the two scores.
- **Finished games** have no Your run or Replay tab. Links to them open the report.
- **NFL stats:** `source` is `espn` at first. Once `picks/grade.py` has graded the game from the official stats, the report is written again with those numbers (`official`).
- **Bets are settled by `picks/grade.py`**, so the report and the track record follow the same rules. A player who didn't play is left out. One who played without a stat counts as zero.
- **`how`** is `live` or `rebuilt`, copied from the saved picks. The page says so when a game isn't part of the live record.

## What is in a report

| Key | Meaning |
|---|---|
| `final`, `periods`, `box` | The real score, points by quarter, and `[our player id or null, name, {stat: value}]` per side, zeros left out |
| `score`, `team` | `{said, low, high, actual}`: our average, the ends of our 80% range and the result |
| `favorite` | The team we gave the better chance, and whether it won |
| `lines` | The sportsbook's lines: `spread` is the home team's, prices for each side, and `chance`, the home team's chance to win from the moneyline with the cut removed. `source` is `saved` (with our picks, before the game) or `closing` (DraftKings' last lines, from ESPN, for a game whose prices we never saved) |
| `bets` | The saved spread, total and winner picks with their results. `chance` is ours and `book` the sportsbook's with its cut removed, null unless both sides' prices were saved. The page lists them by the gap between the two, apart from `favorite`, because the moneyline pick can be a team we expected to lose |
| `props` | Counts over all props with a line: inside the 80% range, on the side we leaned to, closer than the book's line. `_expected` is what our own chances add up to |
| `players[].lean`, `players[].book` | The side the simulator on its own made likelier, and the side the sportsbook's prices made likelier: `{side, chance, result}`. `side` and `result` next to them belong to the saved pick, which for the NBA is the side that looked better than its price. `book` is null without a price on both sides, which is every NFL prop. `props.book_lean` counts both leans on the props where the book had one |
| `leans` | Our five biggest prop leans and how each ended: the first five of the saved list, as ranked before the game. For a `rebuilt` game the same rule (`biggest` in `picks/save.py`) is run on its numbers from before the game. A player who did not play keeps his place, with the result `void` |
| `best`, `worst` | Props closest to our average for the width of their range, and those furthest outside it. Main stats only, one per player |
| `players` | Every prop with a line. NBA sums such as points + rebounds are left out, because they repeat the others |
| `notes` | `[title, text]`. Every sentence is counted from the files. None guesses why a game went as it did |

## Play feed check

The live NFL play-by-play takes ESPN's quick play feed first. `reports/feedcheck.py` compares it with the summary feed once each game is over (`feed-check.yml`, early each morning) and writes `feed-check.md` and `feed-check.json` here. It compares the two feeds' final versions, not what was on screen during the game.

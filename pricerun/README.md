# The price-only run

A run of its own beside the simulator, built only from the books' player prop prices. It never reads a projection and the simulator never reads
it. Nothing here is shown on the site.

- `combine.py`: one fair number for each prop, and flags on books out of step. Shared by the leagues.
- `run.py`: reads the `prices` branch and saves each game on the `price-run` branch, until kickoff.
- `grade.py`: scores it beside the simulator on the same props.
- `shapes.json`: how widely each stat spreads around its mean, by league. A league runs once it has an entry here.

## One fair number

1. Each book's cut is removed from its over and under.
2. The line most books use is picked. A book at another line is moved there with the stat's shape.
3. The chances are averaged in log odds. With five books or more, the highest and the lowest are left out.

Chances are worked out exactly instead of drawn 10,000 times, which would add only noise. Draws would be needed for bets that join players.

Shapes are negative binomial, variance = a * mean + b * mean^2. The NFL's were fitted on 2021 to 2025 results and checked only on the games they
were fitted on. The NBA's were fitted on DraftKings prices and results from 12 November to 3 December 2026 and checked on later games (4 to 23
December, 13,913 props): 78 to 83% of results fell in the 80% range for each stat, and a chance moved to a line up to half a spread away missed by 1.2 to 1.9
points on average. In the 2026 playoffs it missed by 2.5 to 3.4, because overs won less often there than the prices said. Kicker props have no shape yet, so only books at the most common line count for them.

## Flags

A price is flagged when it would profit by 3% or more if the *other* books' average were right, with at least three others at the same line.
The highest and lowest of the others are left out, so one wild book doesn't get the rest flagged.
When the others had to be moved to that line, the mark is 6% and `moved` is true. The markets in `yes` are never flagged: most books sell only one
side, so their cut can't be removed. A flag says a book disagrees, not that it is wrong; `graded_flags.csv` will show which.

The first time a save sees a prop side flagged it is logged, and [FLAGS.md](FLAGS.md) says how that log is graded.

## Files

`<league>/<season>-wk<week>/<game>.json` holds `paired`, the first run on prices read after the simulator's latest run, and `last`, the latest
before kickoff. `yes` lists markets sold mostly on one side (touchdown scorers, double-doubles, first baskets): player,
name, chance with the books' cut still in, books, a fair chance when a book sells both sides, and the market. No raw prices are kept.

Results come from `data/picks/<league>/results`, so only props the simulator also picked are graded. `record.json` compares Brier scores at the
simulator's own line for its own chance (`sim`), the one pulled toward the line (`pulled`) and this run (`price`). In `better_by`, above zero
means the prices did better, followed by its standard error with a game as one piece of evidence. Prices read after the
simulator ran can know a little more. A game where that gap is over an hour is left out. The NBA's last run is minutes before the tip, so when no
newer prices came the latest ones are used if they are at most half an hour older. `after` in `graded.csv` is the gap in minutes.

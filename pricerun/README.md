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

Shapes are negative binomial, variance = a * mean + b * mean^2, fitted on 2021 to 2025 results. They were checked only on the games they were
fitted on. Kicker props have no shape yet, so only books at the most common line count for them.

## Flags

A price is flagged when it would profit by 3% or more if the *other* books' average were right, with at least three others at the same line.
The highest and lowest of the others are left out, so one wild book doesn't get the rest flagged.
When the others had to be moved to that line, the mark is 6% and `moved` is true. Touchdown scorers are never flagged: most books sell only one
side, so their cut can't be removed. A flag says a book disagrees, not that it is wrong; `graded_flags.csv` will show which.

## Files

`<league>/<season>-wk<week>/<game>.json` holds `paired`, the first run on prices read after the simulator's latest run, and `last`, the latest
before kickoff. `yes` lists touchdown scorers: player, name, chance with the books' cut still in, books, and a fair chance when a book sells both
sides. No raw prices are kept.

Results come from `data/picks/<league>/results`, so only props the simulator also picked are graded. `record.json` compares Brier scores at the
simulator's own line for its own chance (`sim`), the one pulled toward the line (`pulled`) and this run (`price`). In `better_by`, above zero
means the prices did better, followed by its standard error with a game as one piece of evidence. These prices were read after the
simulator ran, so they can know a little more. A game where that gap is over an hour is left out.

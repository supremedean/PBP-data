# Matchup intelligence report

Written 2026-12-26. Profiles of teams and players, and the first tests of whether matchups improve projections. **No projection reads this package.** The scheduled simulator runs build the Matchup Nightmares and Traps lists with it, and the Simulator's Matchups page shows them. Which ideas were tried and where each stands: `REGISTRY.md`.

## Result

Pass marks were written before any result (`/mnt/project-files/sim-backtest/matchups/pass-marks.md`). None of the new matchup parts met them, so no projection changes.

- **An opponent's overall effect is real in both leagues.** In the NFL it is proven for rushing yards, completions, attempts, targets and carries, and not for passing yards, receptions or receiving yards. It is the base for the lists of good and bad matchups.
- **Player against scheme is real for targets and too small to matter.** The change before a game is within about 7%, and projections did not improve. Even the exact coverage mix, known in advance, would cut target misses by 0.2% to 0.4%.
- **In the NBA the closing line already holds what a team allows.** Blocks allowed, rebounds allowed and shot diet are leads, not results.

## NFL: player against scheme

Play data 2018 to 2025 with the coverage label, joined to who was on the field. Chosen on 2021 to 2023, checked on 2024 and 2025. Baseline: the live engine's replay (`sim-backtest/blend/replay/`). Negative is better, z counts a game as one unit.

**A. Do habits carry over?** For targets, yes. A player's past share of targets in a scheme, beyond his overall rate, helped predict his next plays in it.

| Targets by | z, 2021-23 | z, 2024-25 |
|---|---|---|
| Man or zone | 4.3 | 2.3 |
| One or two high safeties | 3.6 | 1.4 |
| Pressure or not | 2.7 | 1.1 |
| Blitz or not | 1.6 | 0.8 |

Yards per target, quarterback yards and running back yards by box count showed nothing reliable (z below 2.5 in 2021-23, most near zero or negative).

**B. Does it improve projections?** No. Change in squared miss on targets, position and own habits together:

| Targets by | Real mix of that game, 2021-23 / 2024-25 | Mix expected before the game, weekly data | Same, last season's data only |
|---|---|---|---|
| Man or zone | -0.37% / -0.29% | +0.03% / -0.09% | +0.07% / +0.04% |
| One or two high safeties | -0.19% / -0.19% | 0.00% / -0.10% | 0.00% / 0.00% |
| Blitz | -0.28% / -0.26% | -0.05% / -0.07% | +0.02% / -0.01% |
| Pressure | -0.03% / -0.04% | +0.01% / +0.03% | +0.01% / 0.00% |

- The first column can't be known before a game. It is the most a perfect coverage forecast could add, and it is still small.
- Defenses differ less than it seems, and games vary around the season rate. The expected change in a player's targets was between -7% and +6% in 99% of cases for man or zone.
- For running backs the real box count made yards worse (+1.3%), because boxes fill up when a team is ahead and running anyway. A real mix is only an upper limit where the score doesn't drive it.

**Data traps.** The man label covers 29% of throws in 2022, 42% in 2023, 49% in 2024 and 32% in 2025, so every rate is measured against its own season. Scrambles have no coverage label before 2023.

## NBA: shot diet, position and the opponent

112,000 player games, 2022-23 to 2025-26. First on per-minute rates with real minutes, chosen on 2023-24 and 2024-25 and checked on 2025-26:

| Part | 2023-24 and 2024-25 | 2025-26 |
|---|---|---|
| What the opponent allows overall: points | -0.95% (z -10) | -1.09% (z -8) |
| Same: assists, free throws, blocks | -1.0% to -1.2% | -0.8% to -1.1% |
| Same: threes made, both kinds of rebounds | -0.4% to -0.5% | -0.2% to -1.1% |
| Opponent by position, on top | -0.05% to +0.10% | -0.05% to 0.00% |
| Rim, middle, three and free throw diet, on top | -0.07% (z -2.2) | -0.09% (z -2.4) |
| Pull-up or fast break diet, corner threes, on top | -0.03% to 0.00% | -0.02% to +0.01% |

Then against the live simulator, aimed at the real closing line, in the 244 regular-season games of 2025-26 with a saved line and total. The slope says how much of the expected change is still missing from the simulator: 0 is nothing, 1 is all of it.

| Part | Slope | Change in squared miss |
|---|---|---|
| Points allowed | 0.12 ± 0.16 | +0.42% |
| Assists allowed | -0.09 ± 0.17 | +1.02% |
| Threes made against | 0.03 ± 0.22 | +0.54% |
| Rebounds allowed | 0.54 ± 0.18 | -0.06% |
| Blocks allowed | 0.83 ± 0.24 | -0.59% (z -1.5) |
| Shot diet, points | 1.15 ± 0.37 | -0.19% (z -1.8) |

- **The betting line already carries most of the matchup.** The same games run on a rough total instead of the real one left a points slope of 1.24. A replay without real lines would have shown a false gain, so never test an NBA matchup part that way.
- **A missing shot blocker is real and already priced.** Opponents made 6% to 9% more shots at the rim and scored 3% more. With the real line, points were 0.4% off (z 0.3, 89 games).
- **Leads:** blocks allowed and shot diet. Both need a replay on real lines for several seasons.

## How much an opponent moves an NFL player

**Corrected 2026-12-26.** The first version of this section used 400 sims a game and measured the change and the miss from the same sims. The luck in a player's simulated average then sat on both sides, which made the changes look larger and pulled every share toward one half. It said passing yards came true at 108%; they are not proven. This version takes the change from 2,500 sims and the miss from separate runs.

20 weeks (5, 8, 10, 12 and 16 of 2022 to 2025, no betting line), each game played against the real opponent and against an average team with the same players, venue, weather and random numbers. "Came true" is the slope of the real change on the simulated one, so 1 is all of it. "Proof" is that slope divided by its error. This had no pass mark, and 2024 and 2025 are well-used seasons, so live weeks must confirm it.

| Market | Usual change (sd) | 2nd to 98th percentile | Came true | Proof | Squared miss, real opponent against average one |
|---|---|---|---|---|---|
| Rushing yards, backs | 9.0% | -17% to +18% | 1.30 ± 0.25 | 5.1 | -3.0% (z -2.8) |
| Completions | 3.1% | -7% to +6% | 1.25 ± 0.38 | 3.3 | -1.8% (z -1.9) |
| Pass attempts | 3.0% | -7% to +6% | 1.18 ± 0.36 | 3.3 | -1.8% (z -1.9) |
| Targets | 3.0% | -7% to +7% | 1.20 ± 0.39 | 3.1 | -0.5% (z -1.7) |
| Carries, backs | 6.0% | -13% to +12% | 0.73 ± 0.25 | 2.9 | -0.9% (z -0.8) |
| Interceptions | 13.5% | -27% to +29% | 0.82 ± 0.35 | 2.3 | -0.9% (z -1.0) |
| Passing yards | 3.4% | -7% to +7% | 0.76 ± 0.41 | 1.8 | -0.5% (z -0.5) |
| Receptions | 3.1% | -7% to +7% | 0.74 ± 0.43 | 1.7 | -0.1% (z -0.4) |
| Receiving yards | 3.3% | -8% to +8% | 0.32 ± 0.54 | 0.6 | +0.2% (z +0.6) |
| Passing touchdowns | 6.8% | -15% to +16% | -0.20 ± 0.53 | -0.4 | +1.1% (z +1.4) |

Only markets with a proof of 2 or more go on a list. Passing yards, receptions, receiving yards and passing touchdowns stay off. Interceptions pass by a little and are not in the list builder yet.

## How much an opponent moves an NBA player

The NBA simulator's own opponent effect is too small and noisy to rank players: for points its usual size is 1.2%, and the true effect was 2.4 times larger. The lists use a direct measure instead, what a defense lets players do compared with what those players usually do. 1,235 games of 2024-25 and 2025-26, with the simulator's average-opponent projection as the start. How hard to pull small samples was chosen on 2023-24 and 2024-25, so only 2025-26 is a clean check.

| Market | Usual change (sd) | Came true, both seasons | Proof | 2025-26 only | Squared miss |
|---|---|---|---|---|---|
| Points | 3.4% | 0.85 ± 0.09 | 9.1 | 0.87 ± 0.13 | -0.44% (z -3.8) |
| Rebounds | 3.4% | 0.73 ± 0.12 | 5.9 | 0.85 ± 0.16 | -0.22% (z -1.9) |
| Assists | 5.4% | 0.94 ± 0.10 | 9.6 | 0.86 ± 0.14 | -0.82% (z -4.1) |
| Threes made | 4.2% | 0.99 ± 0.16 | 6.0 | 0.92 ± 0.22 | -0.31% (z -3.0) |
| Blocks | 11.2% | 0.84 ± 0.13 | 6.3 | 0.83 ± 0.20 | -0.82% (z -2.6) |
| Points, rebounds and assists | 3.2% | 0.87 ± 0.08 | 10.6 | 0.87 ± 0.11 | -0.60% (z -4.5) |

This doesn't change the finding above: the closing line already holds points and assists allowed. The list says who has a good matchup, not which price is wrong.

## The lists: Matchup Nightmares and Traps

`python -m matchups.lists nfl|nba` writes one file per league for the coming games to `data/matchups`. `refresh_matchups` in `sim/live.py` runs it after each NFL or NBA run has published. If it fails, the last list stays, and the page drops games that have started. To stop it, remove those two calls; the page then says there is nothing to show.

- **Change:** the player's average against this opponent compared with an average one, times the share that came true (never more than all of it).
- **Score:** where that change sits among the usual changes for the same market, 0 to 100, 50 neutral. It is not a chance to beat a line.
- **Confidence:** High from a proof of 4, Moderate from 3, Low from 2. It drops a level when he is less than 80% to play.
- **NFL:** 4,000 sims of each version is about right, and a full week takes about two minutes on GitHub.

## Tracking the lists

Started 2026-12-27 at Dean's ask, with every game since the lists went live on 2026-12-26. `track.py` keeps each game's rows as they stood in the last list before it started and grades them with the saved picks, daily for the NBA and as NFL snap counts come out. Totals: `data/matchups/results/<league>/record.json`.

- **Against the line:** a Nightmare counts as the over and a Trap as the under, at the last line saved before the game. The totals compare how often that came in with the book's own chance, its cut removed, and with the same bets on everyone who isn't on a list. Money is counted only where a price was saved, so mostly the NBA.
- **Against his average:** how much the players' numbers changed, next to how much the lists said they would.
- **The rules were written before any result was read.** Nothing here is evidence of an edge until the range is clear of zero. With about 50 lined matchups a day that takes weeks, and an edge of a few points takes months.

- **NBA from 2026-12-31:** scores changed (see "NBA ratios" below), so `since` in the record counts those games apart.
- **NFL Trap unders, one fixed test:** in weeks 1 to 16 of 2026, unders on Trap backs' runs and quarterbacks' attempts won 63.7% of 306 against 52.2% for everyone. It was the best of about 180 ideas and was found after looking, so it has to repeat on new games. Rules, fixed before Week 17: score 25 or less, one bet per player and game, at least 174 wins in the first 300 and a profit. Stopped early below 80 wins in 150. `trap_unders` in the NFL record; the wording is at the top of `track.py`.

## What the package does

| File | Does |
|---|---|
| `pull.py` | Pulls small samples toward average, effective sample size, confidence, and the 0 to 100 score |
| `nfl.py` | Defense tendencies (man, two high safeties, blitz, pressure, light and heavy boxes) and how often receivers are looked for in each, as known at a given time |
| `nba.py` | What opponents did against each team compared with their usual, and each player's shot diet |
| `neutral.py` | Plays an NFL game against the real and an average opponent |
| `track.py` | Saves what the lists said before each game and grades it afterwards |
| `lists.py`, `tested.json` | The Nightmares and Traps files, and the test result each market is listed on |

```
python -m matchups.nfl      # about 3 seconds once the files are there
python -m nba.ingest && python -m matchups.nba
python -m matchups.lists nba   # reads data/sim-nba, writes data/matchups/nba.json
python -m pytest -q matchups
```

- **Never guessed.** Coverage for the season being played doesn't exist in free data. Those rows come from last season and say `observed last season only`, or are left out.
- **The score's bands** were set from how opponent effects spread. It is only fed markets with a proof of 2 or more.
- **NBA ratios** compare opponents with their own usual, then with the average defense, so the league average is 1. Until 2026-12-31 the second step was missing. Scoring ran about 3% under players' usual, every defense got credit for it, and the average points score was 36 instead of 50. On 337 games of 2026-27 the evened ratios came closer to the real assists (z 4.6), threes (2.6) and points (2.2), and no different for blocks (0.2). Against book lines it made no edge.
- **Found along the way:** `nba.backtest` stops with an error when a player has more than 80 points, rebounds and assists together, which happened once in 2025-26. Not fixed here, the NBA simulator has its own thread.
- **Credit:** FTN Data via nflverse, CC BY-SA 4.0 (coverage, blitz, box). SportsDataverse, CC BY 4.0 (NBA play-by-play).

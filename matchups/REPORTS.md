# Matchup intelligence report

Written 2026-12-26. Profiles of teams and players, and the first tests of whether matchups improve projections. **No simulator, page or scheduled job reads this package.** Which ideas were tried and where each stands: `REGISTRY.md`.

## Result

Pass marks were written before any result (`/mnt/project-files/sim-backtest/matchups/pass-marks.md`). None of the new matchup parts met them, so no projection changes.

- **An opponent's overall effect is real in the NFL and already simulated.** It is the honest base for a list of good and bad matchups.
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

20 weeks (5, 8, 10, 12 and 16 of 2022 to 2025, 400 sims a game, no betting line), each played against the real opponent and against an average team with the same players, venue, weather and random numbers. The slope is the share of the simulated change that came true. This had no pass mark, and 2024 and 2025 are well-used seasons, so live weeks must confirm it.

| Market | Typical change (sd) | 2nd to 98th percentile | Slope | Squared miss, real opponent against average one |
|---|---|---|---|---|
| Passing yards | 4.0% | -8% to +8% | 1.08 ± 0.35 | -1.7% (z -1.6) |
| Completions | 3.6% | -7% to +7% | 1.30 ± 0.34 | -2.5% (z -2.3) |
| Pass attempts | 3.3% | -7% to +6% | 1.17 ± 0.33 | -2.3% (z -2.0) |
| Rushing yards, backs | 10.0% | -19% to +21% | 1.16 ± 0.23 | -3.0% (z -2.6) |
| Carries, backs | 6.4% | -13% to +13% | 0.64 ± 0.23 | -0.7% (z -0.6) |
| Targets | 4.2% | -9% to +8% | 0.92 ± 0.28 | -0.6% (z -1.5) |
| Receptions | 4.8% | -10% to +10% | 0.59 ± 0.28 | -0.1% (z -0.3) |
| Receiving yards | 5.9% | -12% to +12% | 0.62 ± 0.30 | -0.2% (z -0.4) |
| Interceptions | 15.9% | -29% to +32% | 0.59 ± 0.29 | -0.4% (z -0.4) |
| Passing touchdowns | 8.5% | -17% to +17% | 0.24 ± 0.39 | +0.6% (z 0.7) |

A list can show passing and rushing yards, attempts and targets at full size, and should shrink carries, receptions and receiving yards to about 60%. Passing touchdowns should stay off it. The matching NBA replay is not done. Scripts and the replay are next to the pass marks (`nflneutral.py`, `nfl4.py`, `neutral/`).

## What the package does

| File | Does |
|---|---|
| `pull.py` | Pulls small samples toward average, effective sample size, confidence, and the 0 to 100 score |
| `nfl.py` | Defense tendencies (man, two high safeties, blitz, pressure, light and heavy boxes) and how often receivers are looked for in each, as known at a given time |
| `nba.py` | What opponents did against each team compared with their usual, and each player's shot diet |

```
python -m matchups.nfl      # about 3 seconds once the files are there
python -m nba.ingest && python -m matchups.nba
python -m pytest -q matchups
```

- **Never guessed.** Coverage for the season being played doesn't exist in free data. Those rows come from last season and say `observed last season only`, or are left out.
- **The score is a proposal.** Its bands were set from how opponent effects spread, and it must only be fed parts that passed a test.
- **NBA ratios** compare opponents with their own usual, not with the league, so the league average can sit a little below or above 1. Use `place` to compare teams.
- **Found along the way:** `nba.backtest` stops with an error when a player has more than 80 points, rebounds and assists together, which happened once in 2025-26. Not fixed here, the NBA simulator has its own thread.
- **Credit:** FTN Data via nflverse, CC BY-SA 4.0 (coverage, blitz, box). SportsDataverse, CC BY 4.0 (NBA play-by-play).

# Known engine gaps: end of the first half, first quarter, overtime

Finished 2026-12-25. Tuned on 2021 to 2023. The 2024 to 2026 columns were looked at once, after the changes were final.

All three gaps from the Phase 2 report were real, and all three are smaller now. Only about a third of the missing late field goals are back.

## Results

League-average teams, 40,000 to 60,000 games. "Before" is commit ad76a19. Parameters fitted on 2024 to 2026, as in the Phase 2 table.

| 2024 to 2026 | Real | Before | After |
|---|---|---|---|
| Points, 1st quarter, per team | 4.45 | 4.66 | 4.51 |
| Points, 2nd quarter, per team | 6.99 | 6.84 | 7.04 |
| Points, 3rd quarter, per team | 4.82 | 4.72 | 4.65 |
| Points, 4th quarter, per team | 6.57 | 6.40 | 6.58 |
| Points, whole game, per team | 23.00 | 22.79 | 22.96 |
| Field goals tried in the last 40 s of the half, per team | 0.258 | 0.174 | 0.201 |
| Field goals tried in the last 5 s of the half, per team | 0.157 | 0.068 | 0.103 |
| Field goals tried, per team | 2.04 | 1.91 | 1.95 |
| Timeouts used, per team | 3.82 | 3.51 | 3.99 |
| Overtime games that end tied | 3 of 29 | 24% | 13% |

All ten tolerances still pass. With 2026 held out of the fit, completion rate misses its limit by a hair both before (+1.07) and after (+1.02), against 1.0 allowed.

## What was wrong

**End of the first half**
- The chance of a timeout was fitted on all plays but applied only to plays that ended in bounds, so teams called about 9% too few.
- A team could call a timeout and still see the half run out. Real teams stop the clock with about 3 seconds left and kick. The engine now does the same.
- Timeouts pick up sharply from 75 to 40 seconds left. The engine treated that stretch as one. It now has five steps instead of three, and knows when a team is on its last timeout.
- Plays after which the half ran out were left out of the clock model, which gave teams in their own half too many extra snaps.
- Penalties took a full-game amount of time off the clock. Inside two minutes they take about 4 seconds.
- Throws in the last 40 seconds now go deeper, and teams without timeouts aim for the sideline.

**First quarter**
- Teams throw shorter in the first quarter: 7.0 yards downfield against 7.6 in the second and third in 2021 to 2023, and 7.7 against 8.1 in 2016 to 2020. The engine used one depth for the whole game. Each quarter now has its own shift.

**Overtime**
- Under the old rules 7 of 102 real overtime games ended tied (2017 to 2023). The engine, played under those same rules, gave 16%. It now gives 11%, which the real sample cannot tell apart from 7%.
- When a field goal wins, real teams run the ball and often kick before fourth down. The engine kept playing for a touchdown.
- Tied with five minutes left in overtime, real teams hurry. The engine played it like the fourth quarter, where a tie is safe.

## Still open

- Late field goals are still short of the real number. Real drives get into range from midfield more often in the last 75 seconds than the engine's do. The causes were found later, on 2026-12-26: see "Late-game scoring" in [REPORTS.md](../REPORTS.md). Fixing them closed 43% of what was left, and did not ship.
- First downs run about 3% high in every quarter (18.4 against 17.8), as before.
- Third-quarter points moved further from the real number (4.65 against 4.82). On 2021 to 2023 they matched (4.50 against 4.49).

## For whoever changes this next

- `sim.models.league.fit` now also returns `air_quarter`, `wait`, `sudden_kick`, `sudden_kneel`, `sudden_pass` and `flag_start`. Older parameter files do not work with this engine.
- The overtime tables use the last seven seasons, because overtime is rare. Everything else still uses three.

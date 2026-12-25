# First touchdown model reports

The merged model, built 2026-12-25 from Model C after an audit of three models. [Model C's own report](REPORTS-model-c.md) has the source checks, label checks, settlement rules and how the player part works. [SCHEMA.md](SCHEMA.md) has the files.

## Summary

- **Where sportsbook prices exist, the numbers follow them.** Closing prices beat all three audited models on 2026 games, and a weight learned on earlier weeks gave the model almost nothing. So the model's weight starts at 0. It fills in what a book leaves out: unlisted players, defenses, no touchdown, team first, anytime and timing.
- **Matching the close is by design.** At weight 0 the model ties the closing market because it copies it. That is not evidence that it can beat it.
- **Without prices, the model stands alone.** No live source of prices is connected yet, so that is every upcoming game today.
- **On its own, it is as good as Model C and no better.** On 1,424 games from 2021 to 2025 its first scorer log loss is 2.934, against 2.932 for C and 3.012 for the simple method.
- **Edges are hidden**, for typed prices too, until the final test is passed.

## What changed from Model C

| Part | Change | Why |
|---|---|---|
| Who scores first | The closing line formula decides. The drive model's weight went from 75% to 0. It still gives timing, opening drives and each club's own first. | It only tied the line on 2021 to 2025 |
| First quarter chance | The 0.967 correction is gone | It was measured on the test seasons. The number now runs high: 71.8% predicted, 68.8% happened |
| Opening kickoff | The 78% league defer rate is gone. Only the difference between the two coaches is used. | It came from 2025 news |
| Fallback rates for "no touchdown" and defenses | Counted on 2016 to 2020 only: 0.52% and 5.68% | They included test seasons |
| Player settings | Six hand-set values were searched on 2017 to 2020. Every try is saved in `sim/params/scoring.json`. | No record of how they were picked |
| Calibration | Now fitted walk-forward, with an extra dial for anytime. Neither dial helped, so both are off. | See below |
| Prices | An importer for saved OddsPapi histories, board checks and the blend | New |
| Labels command | A missing import made it crash. Fixed, with a test that runs it. | Bug |

## Results on 2021 to 2025

Weeks were replayed in order. Settings come from 2017 to 2020.

| Measure | Model | Simple method | Difference, 95% range |
|---|---|---|---|
| First scorer, log loss (lower is better) | 2.9341 | 3.0125 | -0.0784 (-0.0997 to -0.0562) |
| Anytime, Brier per player | 0.1128 | 0.1146 | -0.0019 (-0.0023 to -0.0014) |
| First scorer in the top 3 names | 35.4% | 33.1% | +2.2 points (+0.5 to +3.9) |

**Swap test.** Putting the drive model back at 75% scores 2.9334, and the drive model alone 2.9349. Both differ from the shipped 2.9341 by less than chance. Going back to simple player shares costs 0.078, so the player part is what earns its place.

**Calibration dials.** Each season was corrected with dials fitted on the seasons before it. Sharpening the shares changed log loss by +0.0009 (-0.0012 to +0.0030). The anytime dial changed it by -0.00002 (-0.00016 to +0.00013). The rule was that a dial ships only if the whole range is below zero.

**The 1.5 point calibration target is missed in one group.** Players given over 15% to score first were predicted at 17.6% and scored 19.3% of the time, in 519 player-games. The likely range, 16.1% to 22.9%, includes the prediction. The largest gaps for team first and anytime are 1.2 points.

## Against the simulator

The snap-by-snap simulator also counts who scores. On 2026-12-25 both were replayed on the same 1,359 regular season games from 2021 to 2025, each with only what was public before kickoff. The simulator played each game 5,000 times.

| Measure | Model | Simulator | Simulator minus model, 95% range |
|---|---|---|---|
| First scorer, log loss (lower is better) | 2.9402 | 2.9490 | +0.0088 (-0.0093 to +0.0288) |
| Anytime, Brier per player | 0.1125 | 0.1127 | +0.0002 (-0.0002 to +0.0005) |
| First scorer in the top 3 names | 35.1% | 35.6% | +0.5 points (-1.2 to +2.3) |

- **They are level.** Every range crosses zero. That also holds on 2024 and 2025, which the simulator's settings were not chosen on, except for one: the first scorer Brier, where the simulator is ahead by 0.0030 (0.0003 to 0.0058). One such result among this many can be luck.
- **Both are well calibrated.** For the simulator the largest gap in a bucket of 300 or more is 1.1 points for first touchdown (over 15%: 17.4% predicted, 18.5% happened) and 1.2 points for anytime.
- **Averaging the two looks slightly better than the model alone:** first scorer log loss is lower by 0.0102 (0.0020 to 0.0181) and anytime Brier by 0.0003 (0.0001 to 0.0004). On 2024 and 2025 alone, the first scorer gain is 0.0110 and its range just crosses zero (-0.0007 to +0.0227). The seasons tested are the ones the model was developed on, so the average needs a fresh test before it ships.
- **Limits.** The replay ran without weather forecasts, because the free weather service's daily limit was used up. Both models lean on the closing line. Neither was compared with prices here, because these seasons have none. 2026 was not touched.

Run it with `python -m firsttd.players_backtest`, `python -m firsttd.team --backtest --seasons 2018-2025`, `python -m firsttd.sim_backtest --simulate` (about 40 minutes on 4 cores) and `python -m firsttd.sim_backtest`.

## Prices

- `python -m firsttd.oddspapi RAW_DIR --ids FILE` turns saved OddsPapi replies into price files. It never contacts OddsPapi and needs no key. A player it cannot match is kept as unknown and reported. The price files are not in the repository.
- A board is refused if its prices add to under 90% or over 160%, or if players worth over 35% of the game are missing. The page then says why.
- The close is the last full board before kickoff, because books take everything down in the final minutes.

## The final test

`firsttd/holdout.py` scores 2026 once, after the season's last game. `--freeze` saves a fingerprint of the code, settings and win condition. `--run` refuses if anything changed, if the season is not over, or if a result exists. A changed model must be frozen again, which moves the clean period later.

The model wins only if all five hold:

1. Log loss beats A, B and C, each with a 95% range that excludes zero.
2. Log loss is no worse than the no-vig closing market on the same games.
3. It is within 1.5 points in every calibration bucket with 300 or more player-games.
4. Every game sums to 1 and every ordering check passes.
5. Every label and leakage test passes.

**What is still a clean holdout.** The first 225 games of 2026, through December 24, have been scored for A, B and C, and closing prices for 209 of them were looked at. The choice to follow the market came from those prices. So the full-season result is not a clean test. Only games after the freeze are, about 60 with the playoffs, and that is too few to settle much. The 2027 season is the real confirmation. The merged model's own 2026 score has not been looked at.

At weight 0, condition 2 passes by design, so passing the test would not show that the model finds good bets. The result also gives the model alone against the market.

## Known limits

- **No live prices.** OddsPapi's price history was used for finished games. Whether its plan covers upcoming games has not been checked. The Odds API is a paid option that is built in and switched off.
- **Anytime and team first prices are not blended.** Past closing prices for them were not available. They move with the first touchdown prices.
- **Uncertain players.** Before inactives, a price is multiplied by our own chance that he plays.
- **The final test needs forecasts from A, B and C** for the rest of 2026, made with their own code.

## Tests

`python -m pytest -q firsttd/tests` and `node firsttd/tests/page_check.mjs`. The page check opens the tab in a real browser at five sizes, with edges on, with edges off and with no prices.

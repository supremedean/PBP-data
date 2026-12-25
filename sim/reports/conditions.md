# Weather, venue, travel and rest (input factor 10)

Finished 2026-12-25, for Phase 5. Wind, rain, snow and cold matter and now move the simulator. Travel, playing surface and short weeks do not show up in how plays turn out, so they are left out.

## Result in the full engine

Every regular-season game from 2024 to 2026 with play data (768), simulated with and without conditions, using team strength from the start of the week and the forecast from the day before.

| Per team per game | Real | Without | With | Miss (RMSE) without | With | z |
|---|---|---|---|---|---|---|
| Points, all games | 23.01 | 22.70 | 22.74 | 9.302 | 9.256 | +2.4 |
| Points, 137 bad-weather games | 20.92 | 22.57 | 21.67 | 8.888 | 8.731 | +2.3 |
| Passing yards, all games | 230.7 | 228.4 | 228.7 | 69.01 | 68.65 | +1.8 |
| Passing yards, bad weather | 215.4 | 225.3 | 216.0 | 69.31 | 68.81 | +0.7 |
| Completions, bad weather | 19.9 | 20.5 | 19.8 | 5.36 | 5.35 | +0.3 |
| Rushing yards, bad weather | 115.2 | 122.6 | 124.8 | 44.32 | 44.65 | -1.7 |

- Bad weather means games where the forecast lowers the expected total by 1.5 points or more.
- The points gain is unlikely to be luck. Passing averages in bad weather now match real games, but the smaller misses per game could still be luck.
- **Rushing yards look slightly worse in bad weather,** though that could be luck. Teams run more, as fitted, but the yards did not follow in these seasons. No run-yardage effect of weather cleared the bar.
- Injuries and players are not part of this comparison.
- Expected game totals from ratings miss by 10.54 points. With conditions they miss by 10.46, and the closing line by 10.18.

## What was kept

Fitted on 2014 to 2023 against the weather noted at the stadium, on top of that week's team effects. Shifts are on the logit scale.

| Step | Effect | Check on 2024 to 2026, gain (z) |
|---|---|---|
| Run or pass | wind -0.038 per 10 mph, rain or snow -0.154 | 1.7 (0.3) |
| Completion | wind -0.067, cold -0.038 per 10 °F below 45, rain or snow -0.163 | 0.8 (0.2) |
| Yards after catch | wind -0.052, a week more rest than the opponent +0.049 | 2.6 (0.8) |
| Run yards | coming off a bye +0.051 | 0.3 (0.2) |
| Fourth-down go | cold +0.201 | 5.5 (1.8) |
| Seconds between snaps | cold +0.054 | 3.5 (0.6) |
| Penalties | cold -0.079 | 5.6 (1.6) |
| Field goal made | wind -0.256 | 0.2 (0.1) |
| Field goal or punt | wind -0.329, cold -0.440, altitude +0.461 per 1,000 m | 13.7 (2.3) |
| Extra point | wind -0.317 | 4.8 (2.2) |
| Punt distance | outdoors -0.130, cold -0.204, heat +0.157 per 10 °F above 75 | 14.4 (2.7) |
| Game total, in points | wind -2.98, rain or snow -4.39 | 7.1 (2.1) |

- **The rule was set before the check:** a term needs a z-score of 3 on 2014 to 2023, then a gain over no conditions on seasons held out and again on 2024 to 2026. About 200 terms were tried, so a bar of 2 would have let several flukes in.
- Rain on scrambles cleared the first part and failed the check, so it was dropped.
- **Weakest of what was kept:** the two rest effects. They only just cleared the bar, and the check gain for the bye is close to nothing.
- The simple rival, one effect for outdoor games, does worse on held-out seasons for every step kept. On 2024 to 2026 it does better only for made field goals.
- With the real weather in place of the forecast, the check gain for completions is 7.0 instead of 0.8. Much of what weather does is lost when it is only known a day ahead, mostly because rain is hard to call.
- **Independent check:** the total was fitted from scores alone. Passing the play-by-play effects through the engine gives -2.2 points per 10 mph of wind (scores say -3.0) and -3.1 for rain or snow (scores say -4.4). Same direction, about 70% of the size.

## What did not hold up

Nothing here cleared the bar: time zones crossed, early body-clock kickoffs, short weeks, turf or grass, neutral sites, visitors at altitude, and any effect on sacks, interceptions, throw depth, fumbles or throwaways.

- Heavy rain raising fumbles was in the brief. Lost fumbles show no such rise (z below 1).
- Long field goals were expected to suffer more from wind than short ones. The difference pointed that way but was too small to separate from luck, so one effect covers all distances.
- The closing line does give small credit for extra rest and home altitude, just under a point each. The market blend will carry that.

## How it works

- `sim/models/conditions.py` returns shifts per sim. Each sim draws its own roof state and its own weather around the forecast.
- Shifts are measured from the average game of the last three seasons. Over the 2025 season they average close to zero, so totals do not drift.
- **Forecast to stadium:** each season uses a conversion fitted on earlier seasons only.
- **No forecast yet** (more than 10 days out, or a failed call): the usual weather for that stadium and month from 2011 to 2020.
- **Roofs:** closed and domed games ignore weather. A retractable roof is open with its usual frequency until 90 minutes before kickoff, and is not opened in the rain.
- **Market blend:** a closing line already contains the forecast. `project()` returns the points the weather is worth, so that part can be removed before anchoring to a line.

## Leaks and limits

- Near-observed weather is stored with a time after the game, and a test shows that removing it changes nothing.
- Stadium notes are used only to fit effects, never as an input.
- The 2024 to 2026 seasons have been used as a check before, so they are not untouched.
- **2021 to 2023 are not a fair test of these effects,** because they were fitted on those seasons. No day-before forecast exists for them either, so they run on usual weather for the month. This replaces the blurred weather planned in Phase 0.
- Only 48 games in the check had wind of 15 mph or more, and 42 had rain or snow.
- Taking past weather out of the team effects was tried. It gains almost nothing, so it is not done.

## Commands

```
python -m sim.backtest.conditions --prepare   # once, downloads seasons from 2011
python -m sim.backtest.conditions --write     # fit, select, check and save sim/params/conditions.json
python -m sim.backtest.conditions --engine    # the first table, about 5 minutes
python -m pytest sim/tests/test_conditions.py
```

Weather data by Open-Meteo.com (CC-BY 4.0). Play-by-play and stadium notes from nflverse.

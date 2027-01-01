# NFL simulator reports

## Phase 0: repo summary, data audit and plan

Checked 2026-12-25 (UTC), with 224 of 272 regular-season games finished. No simulator code exists yet, and no existing file was changed.

**Status:** approved by Dean on 2026-12-25. nflverse, ESPN and Open-Meteo were tested directly, except Open-Meteo's Single Runs API, which was only checked in its documentation.

### 1. What changes the plan

| # | Finding | Effect |
|---|---|---|
| 1 | ESPN's feed carries no NFL prop prices. None of the 154,845 entries across all 224 finished games has one. NBA entries do. This is the feed, not a bug in our parser. | No-vig price, fair odds against the book, and Brier against the closing price cannot be computed for NFL today. |
| 2 | ESPN still serves opening and last lines for all 224 finished games of 2026, but returned nothing for the 20 games tried from 2022 to 2025. We have saved only 70 games. | The test against DraftKings lines can cover all of 2026 (about 9,600 props) for free, but no earlier season. |
| 3 | nflverse injury files have one row per player per week, holding the final status. The modified time exists for 2020 to 2024 and is gone from 2025. | Day-by-day practice history cannot be rebuilt for past seasons, and 2025 on needs a conservative publication-time rule. |
| 4 | Open-Meteo's Historical Forecast API stitches together the first few hours of each model run. | It is close to observed weather, so using it as a pre-game forecast would leak. True day-ahead wind, rain and snow forecasts start in 2024. |
| 5 | Participation data exists for 2020 to 2025, including coverage type. There is no 2026 file. | More useful than the brief assumed, but only for fitting, never as a current-season input. |
| 6 | The only scheduled workflow run on record started at 19:19 UTC, for a 13:00 UTC slot. | GitHub cannot promise a run 30 minutes before kickoff. |
| 7 | 200 full sample games take about 1.1 MB of JSON, 217 to 252 KB gzipped. | They do not fit in a 300 KB game file. |
| 8 | Against 2026 DraftKings lines the current model has a Brier score of 0.265. Always saying 50% scores 0.250. | This is the bar to beat, and it is low. Beating the book is a separate, harder test. |

### 2. How the repo works

**Update flow** (`.github/workflows/update-pbp.yml`, cron `23 */4 * * *`, 20 minute limit)

1. `fetch_and_build.py` refreshes ESPN scoreboards and odds, fills missing NFL lines from nflverse `games.csv`, and writes `data/schedule.js`.
2. `update_history.mjs` pulls the site's own stat functions out of `template.html`, runs them on ESPN game summaries, and writes box scores and quarter splits to `data/history/<month>.json`.
3. `update_props.mjs` writes DraftKings lines (`data/props.json`), injuries (`data/injuries.json`) and the last listed line for finished games (`data/lines/<month>.json`).
4. `test-props.mjs` replays the season in date order and writes `data/model-report.json`.
5. `build_page()` copies `template.html` to `index.html`, filling in only the list of history months. The job commits `index.html` and `data`.

Steps 2 to 4 may fail without failing the job.

**Front end.** One page, plain JavaScript, with state in a `state` object and a `render()` function. The Player Props tab is the pattern for the new tab:

- a `<main id="researchView">` container, the `#researchButton` header button, a home card, and a phone tab with `data-go="props"`
- a `state.view==="research"` branch in `render()`
- entries in `buildHistoryState()`, `buildHistoryHash()` and the page-load hash check
- a stylesheet link, and a script tag after the main script

The simulator tab needs the same small additions to `template.html`. Everything else can live in `sim-page.js` and `sim-page.css`.

**Current NFL model** (`props-model.js`). A recency-weighted average per game (half-life 10 games), pulled toward the season average, then adjusted for opponent and for team total from the spread. The spread of results is a negative binomial.

Problems confirmed in the code and data:

- Every game counts equally whatever the snap count. Since 2021, 738 of 18,107 skill-player games (4.1%) had under 40% of the player's usual snap share.
- Games with no target or carry are missing, because box scores only list players with a stat. In 2026 that hides 333 of 3,446 RB, WR and TE games with at least 25% of snaps (9.7%), which pushes averages up.
- Players are keyed by name and team, so a traded player starts again from nothing.

**Other things noticed, not changed**

- `logs/nfl.json` holds all 224 finished games, but no script in the repo writes it. Unless it is updated by hand, it stops at week 15.
- 11 plays in SF at LAR (Melbourne, week 1) are stamped exactly one day late. The neighbouring plays are right, and nflverse has all of them right.
- The NFL schedule fetch covers regular-season weeks 1 to 18 only, so playoff games will not appear.
- Games with no set time are stored as 05:00 UTC (16 games in week 18). These must be treated as "time TBD", not as a kickoff.

### 3. Data source audit

#### nflverse (downloaded and measured)

| Data | Seasons checked | Result | Update timing | Use |
|---|---|---|---|---|
| Play-by-play | 2020 to 2026 | Every played game present. Air yards missing on 6 to 7% of pass plays. | Nightly; corrections settle by Thursday | Core of every model |
| Weekly player stats | 2020 to 2026 | Complete. All 2026 stats compared agree with our box scores. | Nightly | Rates, grading |
| Snap counts (PFR) | 2020 to 2026 | Every played game present, all with a player ID | Checked every 6 hours, depends on PFR | Usage model |
| FTN charting | 2022 to 2026 | Every game present. All 2026 pass and run plays join; 103 of 35,429 missing in 2022. | Within 48 hours of a game | Play action, motion, box, blitz |
| Next Gen Stats | 2020 to 2026 | Weekly rows for players over the site's minimum volume only | Nightly | Separation, time to throw |
| PFR advanced | 2021 and 2026 | Present, weekly by player | Daily | Pressure, coverage |
| Participation | 2020 to 2025 | Coverage and man or zone on about 49% of plays from 2023 (passes) and 39% before | After the season; no 2026 file | Fitting only |
| Injuries | 2020 to 2026 | All teams and weeks. One row per player-week. | 2026 file updated 24 Dec | Availability |
| Depth charts | 2020 to 2026 | By week through 2024, then timestamped snapshots: 221 for 2025 and 364 so far for 2026 | About daily | Next man up |
| Weekly rosters | 2021 to 2026 | Includes game-day inactives | Daily | Truth for who was inactive |
| Officials | 2001 to 2026 | Present | Daily | Penalty rates |
| Schedules | 2021 to 2026 | Closing spread and total on every played game | Every 5 minutes in season | Market, venue, rest |

Gaps to handle:

- **nflverse files are rewritten in place.** The 2021 play-by-play file was last changed on 17 Dec 2026. Provided EPA, expected pass and CPOE values come from models fitted on later seasons. This small leak is hard to avoid with free data, so we will record it and test a version that uses raw yards and success instead.
- **Venue fields are patchy in 2026.** Among played outdoor and open-roof games, 113 of 157 have no temperature or wind. Surface is missing for 159 of 272 games and referee for 207. Roof is missing for 9.
- **Some roof labels at international sites look doubtful,** such as "dome" for Melbourne and "closed" for Madrid. We need our own stadium table.
- **Closing lines have no snapshot time.** They are used as "at kickoff" values and never for a run set earlier than that.

#### ESPN (tested directly)

- All 272 regular-season games match nflverse on ESPN game ID.
- **Prop lines, not prices.** Each entry has an opening value, a last value and an update time. The feed also has longest reception and rush, interceptions, kicking points, field goals and tackles, which our parser skips. Touchdown scorer markets are listed without a price, so they tell us nothing about the book's view.
- **The last value is probably the closing line, but this is not proven.** 57% of main prop entries were last updated after kickoff. If those were live in-game lines, they would sit very close to the final result. They do not: lines updated 2 to 3.5 hours after kickoff miss by 18.7 on average, against 18.9 for the opening line on the same props. The backtest will report results against both, and our own pre-kickoff snapshots will settle it from now on.
- **Injuries.** 800 dated entries, including active players. No history.
- **Game rosters** have `active` and `didNotPlay` flags. How soon they fill in before kickoff has to be watched on a live game day.
- **Playoffs.** The feed already has placeholder games for 16 to 18 January 2027.

#### Weather, Open-Meteo (all tested in Buffalo except Single Runs)

| API | What it returns | Starts | Use |
|---|---|---|---|
| Forecast | Current forecast, including gusts and snowfall | Now | Upcoming games |
| Previous Runs | Value predicted 1 to 7 days earlier | December samples: temperature from 2021; wind, gusts, rain and snow in 2024 and 2025 but empty for 2021 to 2023 | Backtests from 2024 |
| Historical Forecast | First hours of each run, stitched together | Full hourly data returned for 2022 in Buffalo | Measuring weather effects only |
| Single Runs | One full model run | March 2024 for ECMWF, April 2026 for most others | Cross-check |

Free use is non-commercial, under 10,000 calls a day, with CC-BY 4.0 credit. Their terms count a site with ads or subscriptions as commercial.

For 2022 and 2023 backtests, the plan is to blur historical weather with the forecast error measured from 2024 on, and to report those seasons separately.

#### Odds

- Closing spread and total: free, complete.
- Historical player props: The Odds API sells snapshots from 3 May 2023, at 10 credits per market per event for one region. One closing snapshot of 8 markets is about 22,800 credits a season. Nothing will be bought without Dean's approval.

#### Terms

FTN charting and participation data are CC-BY-SA 4.0 and need credit to FTN Data via nflverse. The page will carry credits for nflverse, FTN and Open-Meteo. ESPN's endpoints are public but undocumented, so they can change without notice.

### 4. ID matching

nflverse's player ID (`gsis_id`) will be the main key.

| Match | Result |
|---|---|
| ESPN game to nflverse game, 2026 | 272 of 272 |
| PFR snap rows to `gsis_id`, 2021 to 2026 | 153,533 of 153,534; every offensive snap matches |
| Player-games with an attempt, carry or target that also have a snap row, 2021 to 2026 | 32,326 of 32,326 |
| DraftKings prop players (ESPN ID) to `gsis_id` | 205 of 205 |
| Box score names to nflverse, exact | 4,253 of 4,397 (96.7%) |
| Same, after normalizing accents, suffixes and punctuation | 4,369 of 4,397 (99.4%) |
| Stats compared on those matched rows (yards, attempts, completions, carries, receptions) | No differences |

The 28 unmatched box score rows are mostly nicknames, such as Joshua Palmer, Hollywood Brown and Drew Ogletree. The current box score files keep names, not ESPN IDs. The fix is a small alias table for old rows and ESPN IDs from now on.

Team codes differ in two cases: `LAR` and `WSH` at ESPN are `LA` and `WAS` at nflverse. All kickoff times agree except the 16 TBD games.

### 5. Play log timestamps

- 41,225 plays: 12 have no time, 25 step backwards from the play before.
- Of 32,958 plays matched one-to-one with nflverse, 32,108 (97.4%) agree within 2 seconds. Eight differ by over 2 minutes.
- The simulator will only read this file. For pace it will drop gaps that are negative or over 60 seconds, and use nflverse's `time_of_day` as a cross-check. That field is present on 97% of plays.

### 6. Rules to build in

| Rule | Current | Source |
|---|---|---|
| Regular-season overtime | 10 minutes, both teams get a possession unless the opening drive uses all the time or the defense scores, then next score wins; 2 timeouts each; can tie | NBC Sports, 2025 rules |
| Playoff overtime | 15 minute periods, both teams possess, no ties | NBC Sports, January 2026 |
| Kickoff touchback | Receiving 35, or 20 after landing in play first | 2026 play data: 295 drives start at the 35 and 74 at the 20 |
| 2026 kickoff changes | Onside kick can be declared at any time; one fewer receiver required on the restraining line; out of bounds from the 50 now spotted at the 40 | NFL.com and Buccaneers.com |

NFL Football Operations confirms the 35-yard touchback and that both teams can possess in regular-season overtime. The full text of Rule 6 (kickoffs) and Rule 16 (overtime) is only in the PDF, which was cut off before those sections, so it still has to be read before Phase 2.

Kickoffs changed in 2024 and again in 2025, so kickoff models use 2025 on only. Touchback rates were 64% in 2024, 21% in 2025 and 16% in 2026.

### 7. Baselines

**League averages, regular season, per team per game**

| Season | Points | Plays | Dropback % | Sack % | Completion % | Yards per play | INT | Fumbles lost | TD | FG % |
|---|---|---|---|---|---|---|---|---|---|---|
| 2021 | 22.98 | 62.5 | 61.2 | 5.98 | 65.0 | 5.51 | 0.81 | 0.49 | 2.62 | 85.1 |
| 2022 | 21.88 | 62.1 | 60.1 | 6.42 | 64.4 | 5.49 | 0.77 | 0.54 | 2.43 | 85.0 |
| 2023 | 21.77 | 62.2 | 61.2 | 6.81 | 64.7 | 5.34 | 0.79 | 0.56 | 2.39 | 85.9 |
| 2024 | 22.91 | 61.3 | 60.3 | 6.53 | 65.5 | 5.52 | 0.71 | 0.50 | 2.55 | 84.0 |
| 2025 | 23.01 | 60.3 | 60.1 | 6.52 | 64.6 | 5.43 | 0.70 | 0.46 | 2.56 | 85.6 |
| 2026 to week 15 | 23.11 | 61.2 | 59.9 | 6.58 | 64.2 | 5.44 | 0.75 | 0.52 | 2.56 | 85.0 |

Plays are passes, runs, sacks and scrambles, without kneels, spikes or two-point tries. Sack rate is per dropback.

**Closing line error (mean absolute error, all games)**

| | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Margin | 10.67 | 8.78 | 9.98 | 9.70 | 9.67 | 9.34 |
| Total | 10.81 | 10.40 | 10.17 | 9.77 | 10.42 | 10.39 |

**Current props model on 2026 DraftKings lines** (5,252 props where it makes a projection, pushes removed)

| Stat | Props | Brier, last line | Brier, opening line | Model's average miss | Line's average miss |
|---|---|---|---|---|---|
| All | 5,252 | 0.265 | 0.261 | | |
| Passing yards | 251 | 0.281 | 0.278 | 61.8 | 56.0 |
| Completions | 247 | 0.268 | 0.259 | 4.92 | 4.49 |
| Pass attempts | 248 | 0.294 | 0.291 | 7.35 | 6.48 |
| Passing TDs | 232 | 0.242 | 0.246 | 1.03 | 1.06 |
| Rushing yards | 583 | 0.270 | 0.268 | 24.6 | 22.1 |
| Carries | 468 | 0.287 | 0.267 | 4.21 | 3.55 |
| Receiving yards | 1,582 | 0.259 | 0.261 | 22.9 | 21.3 |
| Receptions | 1,641 | 0.257 | 0.252 | 1.58 | 1.51 |

- Players who took an offensive snap but recorded nothing count as zero (229 props). Players with no offensive snap are treated as void.
- Another 4,402 graded props have no projection, mostly because the model needs four earlier games and a minimum average.
- The site's own Track record leaves out players with no box score row, so its numbers look slightly better.

### 8. Plan

#### Choices already made

- **As-of rule.** Each row stores when it was published and when we fetched it. Where the publication time is unknown, use the latest plausible one. For 2025 and 2026 injuries, a final status counts as known from 4 pm Eastern two days before the game (one day before for Thursday games), to be checked against the 2020 to 2024 modified times.
- **Snapshots start in Phase 1.** Injury reports and pre-kickoff lines cannot be recovered later, so the pipeline saves a compact dated copy on each run. Phase 1 also saves ESPN's 2026 lines for all finished games, before ESPN removes them.
- **Files per game.** A main file under 300 KB with distributions, factors and correlations, and a separate replay file loaded only when the replay opens. The replay file also has to stay under 300 KB, so it will use short codes and store some sims as drive summaries if needed.
- **Repo size.** Pages reads from the repo, so every run adds to its history. Quick runs before kickoff update only the main file. Replay files are written once a day.
- **Timing.** Extra cron slots are placed well before each kickoff window. Every page shows its as-of time and warns when a run is late. A computer or service that triggers runs on time would be new hosting, so that is Dean's call.
- **Speed.** A stand-in loop with array work similar to one game took 0.4 seconds for 10,000 sims. The real engine will be slower. The target is under 60 seconds a game, so a 16-game week fits in the job even without running games in parallel.

#### Phases

| Phase | Work | Done when |
|---|---|---|
| 1. Data store | Loaders, ID map, stadium table, as-of Parquet store, features, snapshots | A planted future row fails the leakage test; London, Germany, Melbourne and daylight saving kickoffs pass; ID match rates hold at the levels above |
| 2. Engine (review) | Vectorized play loop with league-average teams, clock, penalties, overtime, 2026 kickoffs | League averages match section 7 within the tolerances below; invariant and golden-file tests pass |
| 3. Teams and plays | Opponent-adjusted ratings, play calling, fourth downs, pace, pass and run outcomes | Each model beats its simple baseline out of sample |
| 4. Players | Snap share as a distribution, target and carry shares, availability, next man up, QB changes | Partial-game test passes; player stats sum to team stats |
| 5. Context and market (review) | Weather, venue, matchups, market blend, calibration, full backtest | Every acceptance criterion reported with numbers |
| 6. Visuals | Export and the six visuals | Each works on a phone with sample data |
| 7. Automation | Workflow, weekly grading, replacing the NFL projections | The simulator beats `props-model.js` on the same props |

#### Phase 2 tolerances (against the 2024 to 2026 average)

Points ±0.7, plays ±1.0, dropback rate ±1.0 point, sack rate ±0.4 point, completion rate ±1.0 point, yards per play ±0.10, interceptions ±0.06, fumbles lost ±0.06, touchdowns ±0.10, field goal rate ±1.5 points.

#### Models and the baseline each must beat

| Model | Approach | Baseline |
|---|---|---|
| Team strength | Ridge regression on play results with recency weights and a preseason prior | Season average point margin |
| Play choice | Logistic model on situation, plus team and coach offsets | League rate by down and distance |
| Pace | Seconds per play by situation, with team offsets | League average |
| Pass result | Steps: sack, scramble, throwaway, air yards, catch, yards after catch, turnover | League rates |
| Run result | Mixture with a heavy right tail | League distribution |
| Snap share | Beta distribution from recent share, depth chart and status, with an early-exit chance | Last four games' average share |
| Targets and carries | Shares per snap or route, shrunk to position | Season share |
| Matchups | Added one at a time | The same model without it |

#### Backtest

- Walk forward by week over 2021 to 2025, with 2026 kept as the final test. FTN features join from 2022.
- **Games:** measured against closing lines in every season.
- **Players, all seasons:** error, CRPS, range coverage, and calibration at made-up lines set near the pre-game median.
- **Players, 2026:** the same props and lines as `props-model.js`, against both opening and last lines. The no-vig comparison waits for prices.

#### Main risks

- The book's lines miss by less than the current model on every stat above except passing TDs. A calibrated simulator may match the market without beating it, and the page should say so.
- About 5,000 shared props is enough to compare with the old model overall, but 250 is thin for a single passing stat.
- Undocumented ESPN feeds can change. Each loader needs a last-good fallback and a visible as-of time.

### 9. Decisions for Dean

1. **Player prop prices.** Decided 2026-12-25: stay free and grade against the lines only. No free source checked has NFL prop prices, so the page shows fair odds without a book price beside them.
2. **The 11 wrong timestamps** in SF at LAR. Approved 2026-12-25 and fixed.
3. **Playoffs.** Approved 2026-12-25 and added.

### 10. Sources

- nflverse files: https://github.com/nflverse/nflverse-data/releases and https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv
- nflverse update schedule: https://rdrr.io/github/nflverse/nflreadr/f/vignettes/articles/nflverse_data_schedule.Rmd (written November 2024; its note that participation has ended is out of date)
- nflreadr release notes on participation and depth charts: https://cloud.r-project.org/web/packages/nflreadr/news/news.html
- FTN licence: https://rdrr.io/cran/nflreadr/man/load_ftn_charting.html
- Open-Meteo: https://open-meteo.com/en/docs/historical-forecast-api, https://open-meteo.com/en/docs/previous-runs-api, https://open-meteo.com/en/docs/single-runs-api, https://open-meteo.com/en/terms
- NFL Football Operations: https://operations.nfl.com/rules-officiating/featured-rules and https://operations.nfl.com/the-rules/nfl-rulebook/
- The Odds API: https://the-odds-api.com/historical-odds-data/
- 2026 rule changes: https://www.nfl.com/news/nfl-announces-new-playing-rules-bylaws-resolutions-for-2026 and https://www.buccaneers.com/news/kickoffs-tweaked-again-in-nfl-short-list-2026-rules-changes
- Overtime: https://www.nbcsports.com/nfl/profootballtalk/news/2025-nfl-overtime-rules-how-does-it-work-rule-changes-for-2025-season-explained and https://www.nbcsports.com/nfl/profootballtalk/rumor-mill/news/2026-nfl-playoffs-and-super-bowl-overtime-rules-explained
- GitHub Actions: https://docs.github.com/en/actions/reference/limits (6 hour job limit, 10 GB cache) and the `schedule` section of https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows (runs can be delayed or dropped)

## Phase 1: data store and features

Finished 2026-12-25. Everything a projection can see now goes through one gate that hides later data.

### What was built

| Part | Where | What it does |
|---|---|---|
| Loaders | `sim/ingest/nflverse.py`, `weather.py` | Download and cache sources outside git |
| Store | `sim/ingest/store.py`, `build.py` | 13 tables, 2020 to 2026. Every row has a UTC `as_of`; a table without one is refused |
| Player IDs | `sim/ingest/ids.py` | ESPN, PFR and box score names to one ID |
| Stadiums | `sim/ingest/stadiums.csv` | 41 venues with coordinates, altitude, roof, surface and time zone |
| Features | `sim/features/` | Team strength and style, snap-weighted usage, venue, travel, weather, market, injuries |
| Snapshots | `sim/snapshot.py` | Dated copies of prop lines and injury reports, on every site update |

```
python -m sim.ingest.build                    # about 45 seconds once downloads are cached
python -m sim.features.build 2026_16_BUF_DEN  # everything known about one game
python -m pytest sim/tests
```

### Test results

58 tests pass, using the real 2020 to 2026 data.

- **Leakage.** For 8 games from 2021 to 2026, every later number and label in the store was replaced with nonsense. The features came out identical. Changing earlier plays, snaps, stats, injuries, lines or weather does change them, so the test can fail. A planted future row is also ignored.
- **Time zones.** Kickoffs in London, Munich, Madrid, Melbourne, Mexico City and Arizona, and on the day US clocks change. All 2026 kickoffs with a set time match ESPN.
- **IDs.** Every 2026 box score name now resolves, up from 99.4%.
- **Short games.** In a made-up case, a player who leaves after 6 of about 65 snaps keeps their target rate within 3%. Averaging whole games would have cut it by 17%.

### Changes from the plan

- **Injury reports count as public at 8 pm Eastern,** not 4 pm. Against 2020 to 2024 filing times, 4 pm on that day would have caught only 88% of Sunday-game reports as filed; 8 pm covers 98 to 99% across all games.
- **Open or closed roofs** are used only from 90 minutes before kickoff. Before that, the store uses how often that roof has been open.
- **Playoff matchups** become visible five days before the game, so a May view of the schedule cannot reveal who made the playoffs.

### Weather coverage

Day-ahead forecasts exist for every non-dome game played in 2024 to 2026 (650 games). They missed near-observed values by 1.2 °C, 2.8 km/h of wind, 5.2 km/h of gusts and 0.5 mm of rain on average. Pre-game weather is empty for 2020 to 2023; the blurred version for 2022 and 2023 is due in Phase 5.

### Saved lines and injuries

- `data/sim/lines/` holds ESPN's opening and last lines for all 224 finished games of 2026, and every line change seen before kickoff from now on. About 70 KB a week.
- `data/sim/injuries/` adds a row only when a status or practice report changes. This is the day-by-day practice history that nflverse overwrites.

### Known limits

- Decay rates and shrinkage are starting values. Phases 3 and 4 fit them.
- Preseason win totals are not included, because no free source has been found yet.
- Open-Meteo's free limit can refuse some calls on a first full download. Upcoming games go first, and a missing forecast is marked as missing.
- Whether snap-weighted usage beats the current model is a Phase 4 test and has not been measured.

### Site changes in the same pull request

- **Timestamps:** 11 play times corrected in SF at LAR, week 1. Nothing else in the log changed.
- **Playoffs:** rounds are stored as weeks 19 to 22 and get their own buttons on the NFL tab. A game appears once ESPN names both teams. Checked on phone and desktop sizes using last season's wild card games.
- **Update job:** one added step saves the snapshots. If it fails, the rest of the job continues.

## Phase 2: game engine with league-average teams

Finished 2026-12-25. **Status:** approved by Dean on 2026-12-25.

The engine plays full games snap by snap between two average teams, and all ten league averages land inside the tolerances set in the plan. 10,000 games take about 1.1 seconds. There are no real teams or players in it yet; those are Phases 3 and 4.

### League averages, per team per game

| | Real 2024 to 2026 | Simulated | Gap | Allowed | Real 2026 | Simulated without 2026 data |
|---|---|---|---|---|---|---|
| Points | 23.01 | 22.73 | -0.28 | ±0.7 | 23.11 | 22.68 |
| Plays | 60.90 | 60.69 | -0.21 | ±1.0 | 61.16 | 61.01 |
| Dropback % | 60.14 | 60.14 | -0.00 | ±1.0 | 59.89 | 60.59 |
| Sack % | 6.54 | 6.58 | +0.04 | ±0.4 | 6.58 | 6.59 |
| Completion % | 64.83 | 65.03 | +0.20 | ±1.0 | 64.19 | 65.16 |
| Yards per play | 5.47 | 5.52 | +0.05 | ±0.1 | 5.44 | 5.48 |
| Interceptions | 0.72 | 0.72 | +0.00 | ±0.06 | 0.75 | 0.73 |
| Fumbles lost | 0.43 | 0.41 | -0.01 | ±0.06 | 0.44 | 0.42 |
| Touchdowns | 2.56 | 2.57 | +0.01 | ±0.1 | 2.56 | 2.56 |
| Field goal % | 84.84 | 84.48 | -0.36 | ±1.5 | 84.96 | 84.74 |

- The first comparison uses the same three seasons the models were fitted on. Points, plays, touchdowns and turnovers per game are not fitted directly; they come out of the play-by-play rules.
- The last two columns fit only on plays public before September 2026 and compare with 2026. All ten pass, but completion rate sits right at its limit. It went just over in earlier runs (1.02 against 1.0), because passes were completed less often in 2026 than in the three seasons before.
- I looked at the 2026 columns while building, so they are a fair check but not an untouched one.

```
python -m sim.models.league                  # fit, writes sim/params/league.npz (about 80 KB)
python -m sim.engine.check                   # the table above
python -m sim.engine.check --holdout 2026
```

### How a snap works

| Step | Model |
|---|---|
| Penalty before or during the snap | Rate by down and situation, then a real penalty drawn at random |
| Play choice | Logistic model on down, distance, field position, score and time; tables for fourth downs, kneels, spikes and late field goals |
| Pass | Sack, scramble, throwaway, depth, interception, catch, then yards after the catch |
| Run | Yards by field position and distance, with the real long tail |
| Kicks | Field goals by distance; punts and kickoffs drawn from real ones, kickoffs from 2025 on only |
| Clock | Drawn from real gaps between snaps in the same situation, with timeouts and the two-minute warning |

Near the goal line a touchdown hides how far the play would have gone. Yardage tables correct for that, so a 5-yard touchdown run counts as "at least 5".

### Rules checked

- **Clock:** checked against Rule 4 of the 2026 rulebook, and gaps between snaps in real games agree. The clock starts on the snap after an out-of-bounds play only in the last two minutes of the first half and the last five of the second.
- **Kickoffs:** touchback at the 35, onside kick at any time when behind. Confirmed on NFL Football Operations and in 2025 and 2026 play data.
- **Overtime:** 10 minutes in the regular season, both teams may possess, ties allowed. Playoffs use 15-minute periods until someone wins.
- **Still unread:** the full text of Rules 6 and 16. The rulebook PDF is cut off before the end when I open it. The engine relies on the sources above and those in section 6 for them.

### Tests

86 tests pass. New ones check that scores only change by legal amounts, the clock never runs backwards, downs and distance stay legal, and yards move the ball exactly. They also cover overtime, safeties, the two-minute warning, halftime and a fixed-seed golden run. One test found the engine kicking field goals when down four with a minute left (real teams: 0 of 111), which is fixed.

### Known gaps

| Per team per game | Real | Simulated |
|---|---|---|
| Field goals tried | 2.04 | 1.91 |
| First downs by run or pass | 17.82 | 18.31 |
| Timeouts used | 3.82 | 3.49 |
| Kneels | 0.78 | 0.89 |
| Points, 1st quarter | 4.45 | 4.67 |
| Points, 2nd quarter | 6.99 | 6.81 |
| Points, 4th quarter | 6.57 | 6.37 |

- Most of the missing field goals are in the last 40 seconds of the first half. Real teams get slightly more snaps there than the engine does.
- About 1.4% of simulated games end tied. Under the current overtime rules, 3 of 29 real overtime games did, against roughly 1 in 4 in the engine. That sample is too small to tune on, so it needs watching.
- First-quarter scoring is a little high, and a first-quarter prop would inherit that. I have not found the cause yet.
- Not modeled: untimed downs after a penalty, returned two-point tries, and coach's challenges.
- No sub-model has been tested against a simpler baseline yet. That is the bar each one has to clear in Phase 3.
- The spread of results is narrower than in real games (margins vary by 13.0 points against 14.1), as expected when both teams are average.

## Phase 3: team strength, play calling, pace and play outcomes

Finished 2026-12-25. Real teams now play in the engine. Over the three seasons not used for tuning, its game predictions beat season averages and trail the closing line, which is expected before injuries, quarterbacks, weather and the market are added.

### Predicting games

Walk forward by week: each week is fitted only on what was public before its first kickoff. Settings were chosen on 2021 to 2023.

| Average miss (RMSE) | Margin, 2021-23 | Margin, 2024-26 | Total, 2021-23 | Total, 2024-26 |
|---|---|---|---|---|
| Simulator | 10.18 (13.17) | 10.08 (12.93) | 10.88 (13.56) | 10.55 (13.42) |
| Season average | 10.57 (13.50) | 10.32 (13.12) | 10.88 (13.65) | 10.58 (13.46) |
| Closing line | 9.81 (12.76) | 9.57 (12.29) | 10.47 (13.21) | 10.16 (12.99) |

- On margin the simulator beat the season average in all six seasons. The lead over 2024 to 2026 is modest (z = 1.5), so luck is not ruled out for those seasons alone.
- On totals it is barely better than the season average. Do not read anything into its totals yet.
- The gap to the closing line on margin is 0.51 points. The final target is 0.3, and the market blend in Phase 5 is what should close it.
- The spread of simulated results is about right: 78% of 2024 to 2026 margins fell inside the 80% range (estimated from each game's simulated standard deviation).

### Predicting team box scores, 2024 to 2026

This matters most for props, because player volume comes out of team volume.

| Per team per game | Real | Simulated | Miss (RMSE) | Without team style | Season average |
|---|---|---|---|---|---|
| Plays | 60.9 | 60.7 | 8.22 | 8.28 | 8.49 |
| Pass attempts | 32.3 | 32.0 | 7.62 | 7.87 | 7.87 |
| Completions | 20.9 | 21.0 | 5.40 | 5.61 | 5.57 |
| Passing yards | 230.7 | 231.2 | 69.0 | 69.8 | 71.0 |
| Carries | 27.0 | 27.2 | 7.09 | 7.22 | 7.35 |
| Rushing yards | 116.9 | 119.3 | 47.2 | 48.5 | 48.8 |
| Sacks taken | 2.40 | 2.42 | 1.75 | 1.75 | 1.75 |

"Without team style" gives both teams the right overall strength but average tendencies. Style helps everywhere except sacks, where nothing beats the average.

### How it works

- **Team effects.** Each league model predicts every play. What is left over is split between offense, defense and home field by a ridge regression, with older games counting less. There are 11 of these, from pass rate to pace.
- **Overall strength.** Those effects are pulled so hard toward average that teams came out too close together (margins spread 3.2 points against the line's 5.6). So teams are also rated on points scored and allowed. The engine then moves all quality-related effects together until its average score matches that rating.
- **Phase 5 will reuse that last step** to steer the simulator toward a blend of our rating and the market.

### Every model against a simple rival

League models, average over 2022 to 2026, each season predicted from earlier ones. All 12 won in all five seasons.

| Model | Simple rival | Improvement |
|---|---|---|
| Run or pass | Rate by down and distance | 8.4% |
| Fourth-down go | One rate | 48.6% |
| Sack | One rate | 1.3% |
| Scramble | One rate | 0.2% |
| Throwaway | One rate | 0.9% |
| Interception | One rate | 6.1% |
| Completion | One rate | 8.3% |
| Field goal | One rate | 13.3% |
| Run yards | One table | 0.6% |
| Yards after catch | One table | 8.6% |
| Throw depth | One table | 2.4% |
| Seconds between snaps | One table | 24.8% |

Team effects beat both the league average and the team's own season rate for all 11 models, in 2024 to 2025 and again in 2026. The evidence is strong for most. It is weak for three: interceptions, fourth-down go rate and penalties (z between 0.9 and 2.9 across the two periods).

### Differences from the plan

- **Team strength uses points, not EPA.** I tested points, EPA, trimmed EPA and success rate. All four were within 0.1 on 2021 to 2023, and points was the simplest.
- **Pace uses the game clock,** not the wall-clock times in `logs/nfl.json`. The game clock is what decides how many plays fit, and it covers seven seasons instead of one.
- **FTN and Next Gen features are not used yet.** They come in with the matchup work in Phase 5, and stay only if they help.
- **Coaches** are not modeled apart from their team. A coaching change is only picked up as new games are played.

### Commands

```
python -m sim.project 2026_16_BUF_DEN                 # one game from what is public now
python -m sim.backtest.games --seasons 2025 --sims 1000   # about 2.5 minutes a season
python -m sim.backtest.models                         # league models against simple rivals
python -m sim.backtest.tune                           # how the settings were chosen
```

100 tests pass. New ones check that the team pipeline, from raw plays to final scores, gives identical results when every later game is replaced with nonsense.

## Phase 4: player usage, snaps and injuries

Finished 2026-12-25. Every simulated throw and run now goes to a player, so box scores always add up to the team. The settings were chosen on 2021 to 2023 and then checked on 2024 to 2026.

**Status:** done. Weather and betting lines were off for everything in this section. No review stop is due until after Phase 5.

### Result, 2024 to 2026

Projections were made an hour before each kickoff. The rival is the player's per-game average this season, filled in with up to three games from last season.

| Per player per game | Players | Real | Simulated | Miss (RMSE) | Per-game average | Inside 80% range |
|---|---|---|---|---|---|---|
| Snaps | 17,823 | 32.2 | 31.9 | 11.9 | 15.9 | 80% |
| Pass attempts | 1,505 | 30.5 | 30.5 | 9.5 | 11.0 | 77% |
| Completions | 1,505 | 19.8 | 19.6 | 6.5 | 7.4 | 76% |
| Passing yards | 1,505 | 219.4 | 217.5 | 79.3 | 88.3 | 78% |
| Passing touchdowns | 1,505 | 1.44 | 1.39 | 1.14 | 1.20 | 79% |
| Interceptions | 1,505 | 0.66 | 0.74 | 0.82 | 0.86 | 83% |
| Targets | 11,096 | 3.90 | 3.80 | 2.41 | 2.54 | 82% |
| Receptions | 11,417 | 2.58 | 2.49 | 1.86 | 1.93 | 81% |
| Receiving yards | 11,247 | 29.2 | 28.2 | 26.1 | 26.7 | 82% |
| Receiving touchdowns | 9,181 | 0.22 | 0.20 | 0.46 | 0.48 | 79% |
| Carries | 4,952 | 7.52 | 7.58 | 4.20 | 4.72 | 83% |
| Rushing yards | 5,123 | 32.2 | 32.9 | 26.1 | 27.8 | 80% |
| Rushing touchdowns | 4,933 | 0.27 | 0.28 | 0.52 | 0.55 | 79% |

- The simulator misses by less than the average on all 13 stats, in 2021 to 2023 as well. On 2024 to 2026 every gap is well beyond luck (z of 3.8 or more).
- **Ranges are honest for most stats.** The goal is 77% to 83% inside the 80% range. Completions fall just short (76.2%) and carries are just over (83.3%).
- **Player news helps the game score too.** The average miss on margin dropped from 10.07 to 9.94 points once players were added.
- **Quarterback changes.** In the 196 cases where a team started someone new, our team rating was 3.6 points too high on that team. With players in, it is 2.1 too high. On 2021 to 2023 the error went from 2.1 to 0.2.

### The partial-game test: passed for most prop stats, not for all

The brief asks that players whose last game was cut short (under 40% of their usual snaps) are projected no worse than others. I compared their average miss with that of players who had a normal game and the same projected number.

| Miss compared with matched players | 2021 to 2023 | 2024 to 2026 | 95% range, 2024 to 2026 |
|---|---|---|---|
| Snaps | 29% worse | 15% worse | 8% to 23% |
| Targets | 11% worse | 9% worse | 2% better to 20% worse |
| Receptions | 2% worse | 3% worse | 7% better to 16% worse |
| Receiving yards | 1% worse | 3% worse | 9% better to 15% worse |
| Carries | 3% worse | 21% worse | 2% to 41% |
| Rushing yards | 5% worse | 14% worse | 5% better to 35% worse |

- The old problem is gone. A six-snap game no longer drags a player's rates down, and the averages after a short game are on target.
- What remains is real uncertainty: nobody knows how much a player coming back will be used. Those players now get wider ranges.
- The first check on 2024 to 2026 was worse (22% on snaps). I then improved the model for these players, choosing the change on 2022 and 2023, and checked again. So this row has been looked at twice.

### How it works

- **Who plays.** Before the inactive list is out, each sim draws who is active, using past players with the same injury status, practice status and size of role. A questionable, limited player has suited up 64% of the time.
- **How much.** A snap share is predicted from recent games, depth chart, injury report, a short last game, a new team, and how much playing time is up for grabs in the position group. Each sim then draws a share from what really happened to players with that prediction, so early exits and benchings are included.
- **Who gets the ball.** Targets and carries per snap mix a recent rate (four-game half-life) with a longer one. Every snap counts the same, so a six-snap game adds six snaps of evidence. Work near the goal line has its own factor.
- **Next man up.** If someone is out, their share goes to the players who remain, mostly at the same position.
- **How well.** Passers, receivers and runners shift the outcome of their own plays: throw depth, catches, yards after the catch, sacks, scrambles, interceptions and run yards. All ten effects beat "no difference between players" on 2024 to 2026, though three gains could be luck (passers on yards after the catch and on interceptions, and runners).
- **Quarterback changes.** The team's effects already contain its usual quarterback. A different starter moves them by the difference between the two. A quarterback with little history is assumed to play like past newcomers, who were clearly worse.
- **Leaving early.** A starting quarterback can leave mid-game, and the backup then takes over for good.
- **Game-to-game variation.** Offenses stray from their level by more than luck on each play explains. That spread was measured and is now drawn once per sim, which is what made the passing ranges wide enough.
- **Reasons.** Each player carries short sentences on what changed: injury status, a teammate out, a growing role, a short last game.

### Left out or not working

- **Offensive line and defensive starters who are out** had no effect of their own in this test. Phase 5 added them.
- **Defense against a position** was tested in the matchup work and made 2024 to 2026 slightly worse, so it is not used.
- **Quarterbacks run a little too much** (about half a carry a game), and interceptions are about 10% too high. Phase 5 fixed this.
- Longest catch and longest run are simulated but not graded here.
- **P(over) at a line near the player's average:** nine of ten buckets are within 3 points of what happened. The exception is the highest one, where 93% came in 83% of the time (223 cases). Split by stat, 47 of 69 buckets with 100 or more cases are within 3 points, so this is not good enough yet. The test against real lines is in Phase 5.

### Commands

```
python -m sim.project 2026_16_BUF_DEN                        # one game, with player lines and reasons
python -m sim.backtest.players --seasons 2025 --sims 1000    # about 3 minutes a season
python -m sim.backtest.partial <players file>                # the partial-game test
```

New tests check that player totals equal team totals in every sim, that no count is negative or impossible, that an inactive player gets nothing, and that later data never changes a projection.

## Phase 5: weather, matchups, betting lines and the full backtest

Finished 2026-12-25. This section is the full test of everything together. The parts below it explain each piece.

**Status:** done. Four of the five acceptance targets that Phase 5 can measure are met, one of them only after the final calibration step. The partial-game target as first written is missed for snaps and carries. On 2026-12-25 Dean replaced it with one on the 80% ranges, which is met (see the short-game follow-up at the end). Dean waived the review stop on 2026-12-25.

### Acceptance targets, 2024 to 2026

| Target | Result | Met |
|---|---|---|
| P(over) within 3 points in every bucket with 100 or more props | Raw: six of eight buckets are off by more than 3 points. After the calibration step: both are within 2 points | Only after calibration |
| 80% ranges hold the result 77% to 83% of the time | All 13 player stats, 78.2% to 82.6%. Margins 83.0%, totals 82.3% | Yes |
| Prop Brier score better than `props-model.js` | 0.2507 against 0.2645 on the same 5,265 props (z = 5.7) | Yes |
| Margin miss within 0.3 points of the closing spread | 9.54 against 9.57 | Yes |
| Partial-game test, as first written | Snaps 15% worse, carries 24% worse. The other four are within noise | No |
| Partial-game test, new target: 80% ranges after a short game hold the result 77% to 83% of the time | All six stats, 78.2% to 82.1% | Yes |

The other two targets, run time on GitHub and the visuals on a phone, belong to Phases 6 and 7.

### Players against real lines, 2026

DraftKings' last listed lines, projections made an hour before kickoff, 1,000 sims a game.

| | Props | Brier | Miss on the whole distribution (CRPS) |
|---|---|---|---|
| Simulator | 5,265 | 0.2507 | 9.28 |
| `props-model.js` | 5,265 | 0.2645 | 9.79 |
| Simulator, all stats it covers | 15,184 | 0.2545 | 9.44 |
| The same, after calibration | 15,184 | 0.2489 | 9.21 |
| Always saying 47.6%, the real share of overs | 15,184 | 0.2494 | |

- **The simulator clearly beats the current model.** It is the better source for the Player Props tab.
- **It has not been shown to beat the book.** Uncorrected, it scores worse than a coin flip at the book's own line. Corrected, it is about level with always giving the average share of overs.
- **It does know something the line does not.** The best fit gives its disagreements with the book about a quarter of their stated size (0.25, 95% range 0.14 to 0.33). Zero would mean they are worthless.
- **Against opening lines** it scores 0.2465 against 0.2610 for the current model. This flatters both, because the projections use news from after the line opened. For the same reason, lines moving toward the simulator more often than away (4,990 against 3,278) is not proof of closing line value. Only live runs can show that.

### Calibration, before and after

The brief asks for a final correction only if the raw chances are off. They are:

| Raw chance of the over | Said | Happened | Props |
|---|---|---|---|
| 10-20% | 15.9% | 41.7% | 163 |
| 20-30% | 26.3% | 43.6% | 764 |
| 30-40% | 35.9% | 43.3% | 3,138 |
| 40-50% | 45.1% | 47.6% | 5,851 |
| 50-60% | 54.2% | 50.4% | 4,031 |
| 60-70% | 63.7% | 52.5% | 1,050 |
| 70-80% | 73.2% | 53.6% | 138 |

| Corrected chance | Said | Happened | Props |
|---|---|---|---|
| 40-50% | 46.9% | 47.4% | 13,275 |
| 50-60% | 50.7% | 48.8% | 1,836 |

- The correction (`sim/calibrate/trust.py`) pulls each chance toward the book's line. It is refitted each week on finished weeks only, and the table above was made that way.
- It moves the whole distribution, so the chart, ranges and alternate lines agree. Props without a line stay as simulated.
- **The price:** most props end up close to 50%. That is the honest reading of the evidence so far. The page shows the simulator's own chance next to the corrected one.
- The calibration target is easier to meet when nearly every chance sits in two buckets. Meeting it does not mean the simulator picks winners.
- It was fitted on one season of lines, because the free sources have no others.

### Players against their own averages

Miss (RMSE) per player per game, with the share of results inside the 80% range. The rival is the per-game average, as in Phase 4.

| | Simulator, 2021-23 | Average | Inside 80% | Simulator, 2024-26 | Average | Inside 80% |
|---|---|---|---|---|---|---|
| Snaps | 11.80 | 16.32 | 79.8% | 11.86 | 15.90 | 80.3% |
| Pass attempts | 8.77 | 10.84 | 79.8% | 9.54 | 11.04 | 78.2% |
| Completions | 6.16 | 7.41 | 78.2% | 6.50 | 7.43 | 78.2% |
| Passing yards | 73.4 | 86.7 | 80.3% | 77.9 | 88.3 | 80.1% |
| Passing touchdowns | 1.05 | 1.11 | 81.9% | 1.12 | 1.20 | 79.2% |
| Interceptions | 0.90 | 0.94 | 81.3% | 0.83 | 0.86 | 82.6% |
| Targets | 2.44 | 2.54 | 81.9% | 2.40 | 2.54 | 82.4% |
| Receptions | 1.89 | 1.96 | 80.7% | 1.85 | 1.93 | 80.8% |
| Receiving yards | 26.2 | 27.0 | 80.9% | 25.9 | 26.7 | 82.3% |
| Receiving touchdowns | 0.45 | 0.47 | 80.0% | 0.46 | 0.48 | 79.3% |
| Carries | 4.31 | 4.92 | 79.8% | 4.20 | 4.74 | 81.7% |
| Rushing yards | 26.0 | 28.2 | 79.2% | 26.1 | 27.9 | 79.5% |
| Rushing touchdowns | 0.49 | 0.51 | 80.0% | 0.52 | 0.55 | 78.3% |

At made-up lines near each player's average, the two highest buckets on 2024 to 2026 are still too confident: 85% came in 81% of the time (436 cases) and 93% came in 85% of the time (240 cases). The same two are off on 2021 to 2023.

### Games against closing lines

| | 2021 to 2023 (815) | 2024 to 2026 (768) |
|---|---|---|
| Margin miss, simulator and line | 9.83 and 9.81 | 9.54 and 9.57 |
| Total miss, simulator and line | 10.46 and 10.47 | 10.22 and 10.16 |
| Margins inside the 80% range | 84.3% | 83.0% |
| Totals inside the 80% range | 81.0% | 82.3% |
| Win Brier, simulator and moneyline | 0.2163 and 0.2155 | 0.2096 and 0.2080 |
| Record against the spread | 387-390-28 | 408-340-12 |
| Record on totals | 425-376-7 | 354-400-3 |

- **Matching the line comes from copying it.** The simulator is steered to the closing spread and total, so this is not a sign of skill.
- **The 408-340 spread record is not an edge.** The seasons before it were even, and the picks rest on gaps to the line that average close to zero. A record this far from even turns up by luck about once in 80 tries, and this check has been run several times.
- Margin ranges are slightly too wide on 2021 to 2023.
- Games have beaten the total by 1.3 points on average since 2024, but not before. No correction is applied.

### The partial-game test

Miss compared with players who had a normal last game and the same projected number:

| | 2021 to 2023 | 2024 to 2026 | 95% range, 2024 to 2026 |
|---|---|---|---|
| Snaps | 29% worse | 15% worse | 7% to 23% worse |
| Targets | 11% worse | 8% worse | 2% better to 19% worse |
| Receptions | 2% worse | 2% worse | 8% better to 12% worse |
| Receiving yards | about the same | 3% worse | 9% better to 18% worse |
| Carries | 4% worse | 24% worse | 2% to 48% worse |
| Rushing yards | 7% worse | 16% worse | 6% better to 40% worse |

For runners and receivers the averages after a short game are on target, and the simulator still beats the per-game average for them on RMSE. What is left is uncertainty about how much a returning player will be used. A separate piece of work is looking at it.

**Quarterbacks after a short game are a weak spot.** In 37 cases on 2024 to 2026 they were projected for 201 passing yards and threw for 145, and the simulator did no better than the average on attempts and completions. On 2021 to 2023 (25 cases) it was on target, 217 against 213. That is too few to say why.

### What each piece added

- **Weather** is worth about 0.05 points a game per team when there is no line, and makes passing averages right in bad weather. With a line, it changes how the points are scored more than how many. See [conditions.md](reports/conditions.md).
- **Scheme matchups** gave no lift and are not used.
- **Missing starters.** Missing linemen lower run yards and missing defenders raise yards after the catch. Both effects are small.
- **The closing line** brings the margin miss from about 10.1 to 9.6.
- **Engine fixes** put scrambles and interceptions back on the real averages, and close about a third of the gap in late first-half field goals. See [engine_gaps.md](reports/engine_gaps.md).

### Read these numbers with care

- 2024 to 2026 has been looked at several times, and it helped decide which weather effects stayed. It is no longer a clean test. The 2026 props have been graded about three times. Live weeks will be the clean test.
- Forecasts of wind, rain and snow made a day ahead exist only from 2024 on.
- Closing lines in this test are one step fresher than what a run earlier in the day will have.
- Still open: rushing yards about 7 a team too high in bad weather, first downs about 3% high, and third-quarter points 0.17 low.

### Commands

```
python -m sim.backtest.players --seasons 2025 --sims 1000     # the full replay of a season
python -m sim.backtest.lines <scores file>                    # games against closing lines
python -m sim.backtest.props <projections file> --against old --trust-lines
python -m sim.calibrate.trust <projections file>              # refit the calibration step
python -m sim.project 2026_16_BUF_DEN --no-market             # one game without the betting line
```

## Phase 5, part: scheme matchups

Done 2026-12-25. **Nothing ships.** Matching offensive styles against defensive styles did not improve predictions, so the engine and its parameters are unchanged. The test code stays, so this can be re-run as seasons are added.

### What was tried

Every test starts from the shipped team effects, which already know how good each offense and defense is at each step of a play. The question is whether a pairing of styles adds anything on top.

| Test | Tried | Result |
|---|---|---|
| Planned ideas, such as deep passing against two-high safeties, or slow throwers against the blitz | 50 | None passed. The strongest reached z = 2.1 on 2021 to 2023. With 50 tries, luck alone reaches 3.4 one time in 20. |
| Every pairing of 18 offensive and 18 defensive styles, on 8 outcomes | 2,592 | 4.8% looked significant. With offenses paired to the wrong defenses it was 4.9%. |
| The same pairings, early seasons against late ones | 2,592 | Correlation 0.016, so what looked good early did not carry over. |
| Rematches: does a surprise in the first meeting of a season come back in the second? | 524 pairs | No. None of the 8 outcomes showed a positive correlation beyond chance (0.03 at most, against 0.04 expected from luck alone). Scrambles and yards after catch came out negative, which is the opposite of a matchup effect. |
| Defense by target position (RB, TE, WR) and by short or deep throws | 23 | None was convincing early and also held up late. Defenses seemed to shift targets toward or away from RBs and WRs in 2021 to 2023 (z = 2.4 and 2.7), but using that made 2024 to 2026 slightly worse. The one late standout was an offense's own tight-end yards after catch (z = 2.5). It was weak early (z = 0.8), one in 23 can do that by luck, and per-player rates cover it. |

The two strongest planned ideas, deep passing against the blitz and slow throwers against the blitz, both made predictions worse in 2024 to 2026.

### Could the test have missed something?

- **Effects big enough to matter: unlikely.** The largest effect still plausible for a planned idea is about 0.8 points of completion rate, 0.7 points of pass rate or 0.3 points of sack rate, when both teams are clearly unusual (one standard deviation) in the style.
- **Checked by planting fake effects.** An effect of 0.05 on the logit scale, about 1.2 points of completion rate, scored z = 4 to 6 for run or pass, throw depth, completions, yards after catch and run yards. The test is weaker for sacks, scrambles and interceptions (z = 2 to 3), because they are rarer.
- **Not covered:** one player against another, such as a cornerback following a receiver. No free source has current data for that.

### How it works

- **Styles, offense and defense side of each:** shotgun, blitz, pressure, time to throw, play action, motion, screens, box count, man coverage and two-high coverage, plus the eight team effects. Each is adjusted for opponent and uses only what was public before the week.
- **Data limits:** FTN charting (play action, motion, screens, box) starts in 2022. Blitz and pressure come from PFR, which goes back further. Coverage charting comes out once a year, so only earlier seasons' coverage is used. Its exact release date was not checked, so the test assumes March 1.
- **Choosing and checking:** ideas were written down first, chosen on 2021 to 2023, then frozen and scored once on 2024 to 2026.

### Commands

```
python -m sim.backtest.tune      # writes the team leftovers both tests start from
python -m sim.backtest.scheme    # style against style, about 15 seconds. --all lists every idea
python -m sim.backtest.funnel    # defense by position and depth, about 20 seconds
```

Charting data: FTN Data via nflverse, CC-BY-SA 4.0.

## Phase 5, part: missing linemen and defenders

Done 2026-12-25. **Two small effects ship,** as `sim/models/absent.py`. They are not switched on in the engine yet. Without regular linemen an offense gains less per run, and offenses gain more after the catch against a defense that is missing starters. Sacks, scrambles and completions showed nothing reliable.

### What ships

| Effect | Per missing starter | z, 2021-23 | z, 2024-26 | Gain, 2021-23 | Gain, 2024-26 |
|---|---|---|---|---|---|
| Offensive line out: run yards | -0.035 | 2.2 | 3.0 | 0.9 | 4.6 |
| Defenders out: opponent's yards after catch | +0.032 | 3.7 | 2.6 | 7.0 | 3.2 |

- Effects are on the logit scale, fitted on 2021 to 2023 and frozen. Gain is in log-likelihood on seasons the fit had not seen. Above zero beats no effect.
- **In yards,** one missing lineman costs about 2.6 rushing yards a game (2.5%). One missing defender gives up about 1.9 passing yards. That is with average teams and no betting line.
- **How often it matters:** the line is missing at least one full starter by this count in about one game in seven.

### What was tried

18 ideas, each with three ways of counting who is missing, so 54 tests. Every test starts from the shipped team effects and holds a change of quarterback fixed. The rule, written down before the results: z above 1.64 in the expected direction on 2021 to 2023 and a gain on held-out seasons, then the same again on 2024 to 2026.

| Asked for | Result |
|---|---|
| Line out: run yards | Ships |
| Line out: sacks | 3 to 6% more by one count, but within luck, and the other two counts disagree |
| Line out: scrambles | Slightly fewer, the opposite of what was expected |
| Defenders out: yards after catch | Ships |
| Defenders out: completions | Right direction, too small to confirm |
| Defenders out: run yards | Passed early (z = 2.7), fell just short later (z = 1.6) |

### How sure is this

- **Luck across 54 tries:** with absences shuffled between teams, at least one effect shipped in 11% of runs. The yards-after-catch effect also beats the strictest bar, the best early z that luck reaches one time in 20 (2.9). The run-yards effect does not on 2021 to 2023 alone; its case rests on holding up later.
- **Placebo:** an offense's own missing defenders do not change its run yards (z = 1.3), and the other team's missing linemen do not either (z = 0.4). For yards after catch, the two placebos came out at z = -1.7 and -1.2.
- **Not just bad teams:** both effects stay when each team is compared only with itself in the same season (z = -2.7 and 4.2).
- **One caution:** for run yards, next week's absences predict this week's result better than this week's do (z = -3.3 against -1.5 when both are used). Linemen hurt during the game would cause that, and the link fades for absences two and three weeks away. So the true effect of a known absence could be smaller than the table says.
- **One choice was close.** For linemen, counting the injury report alone and counting everyone unavailable gained the same on 2021 to 2023 (0.9 each). I took the second, which had the higher z there. I had already seen that it also did better later.
- **Weak spot:** sacks and scrambles are rare, so a real effect of 0.05 would score only z = 1 to 2 here. "Nothing reliable" does not mean "no effect" for those two.

### What the betting line says

The line already lowers an offense by 0.6 to 0.7 points per missing lineman compared with our own rating, and real scores agree (0.6 in 2021 to 2023, 1.4 in 2024 to 2026). For linemen there is no reliable edge left against the line itself. Offenses did score 0.5 to 0.9 points more than the line expected per missing defensive back (z = 1.3 and 1.9), which is a hint among 24 comparisons, not a finding. Once a game is aimed at the line, this effect mostly changes how the points are scored, with less from the run, and hardly changes how many.

### How it works

- **Starter:** played at least half his side's snaps in two or more games over the past year, and in his typical recent game.
- **Missing:** inactive, on a reserve list, or listed out or doubtful. Players who were cut or traded do not count.
- **Linemen** count by their share of the team's recent snaps, so someone out for two months counts for little: the team's rating already reflects playing without him.
- **Defenders** count as the number missing now, less the team's own recent average. A defense getting starters back is credited.
- **Timing:** shifts are zero until a team names who is out, or until the day before the game. Counted 20 hours before kickoff, the run-yards effect is as strong (z = 2.4 later), while yards after catch no longer beats no effect in 2024 to 2026. Runs after the inactive list matter most for that one.
- **Not covered:** how good the missing player is. Every starter counts the same, because no free source rates linemen every week.
- The full game replay has not been run with these effects. That happens in the combined Phase 5 backtest. Its 2021 to 2023 results will flatter them slightly, because they were fitted there.

```
python -m sim.backtest.tune      # writes the team leftovers the test starts from
python -m sim.backtest.absent    # a few seconds. --write saves the effects
```

## Phase 5, part: market anchoring and grading

Finished 2026-12-25. This covers the market prior and the grading tools. It was tested before weather and players were combined with it. The final numbers are in the Phase 5 section above.

### Games: aim at the closing line

The engine can now be steered toward any mix of our own team rating and the market. Our rating earned no share next to the closing line, so the target is the line itself.

| Share of our rating that fits best (standard error) | 2021-23 | 2024-26 |
|---|---|---|
| Margin | +0.02 (0.14) | -0.21 (0.13) |
| Total | -0.04 (0.15) | -0.08 (0.15) |

The choice was made on 2021 to 2023. A share is used only when it is more than two standard errors above zero. With no public line, our own rating is used unchanged.

Regular-season games, 2,000 sims each, every week fitted only on what was public before it:

| Average miss | Margin, 2021-23 | Margin, 2024-26 | Total, 2021-23 | Total, 2024-26 | Win Brier, 2021-23 | Win Brier, 2024-26 |
|---|---|---|---|---|---|---|
| Aimed at the line | 9.80 | 9.57 | 10.43 | 10.16 | 0.2153 | 0.2083 |
| Aimed at our rating | 10.14 | 10.08 | 10.81 | 10.51 | 0.2266 | 0.2214 |
| The closing line itself | 9.81 | 9.56 | 10.47 | 10.15 | 0.2155 | 0.2078 |

- **Margin target met.** The limit was 0.3 points behind the closing line; the gap is 0.01. This comes from copying the line, not from beating it.
- **No edge on spreads or totals.** Against the closing line in 2024 to 2026 the picks went 391-361-12 on spreads and 371-390-3 on totals. That is what chance gives.
- **The spread of results is about right.** In 2024 to 2026, 81.0% of margins and 80.3% of totals fell inside the 80% range.
- **Win chances match the moneyline** to about 2 points on average, though the moneyline is never used.
- **Player volume gains too.** Team passing yards miss by less when aimed at the line (RMSE 66.97 against 68.96 in 2024 to 2026, z = 5.8), and so do completions. Carries and plays hardly change. Sacks were slightly worse in 2021 to 2023 (z = 2.1).
- **Games have beaten the total** by 1.3 points on average since 2024. In 2021 to 2023 the simulator was 0.2 too high. No correction is applied, because the tuning seasons do not support one.

Anchor last, after quarterbacks, injuries, weather and matchups. The closing line already includes them. A line from earlier in the week knows less, and our rating might deserve some weight then. That cannot be tested, because the free sources keep only the closing line.

### Players: how grading works

Every model writes the same file: one whole distribution per game, player and stat. The grader refuses files that hold anything from after kickoff.

- **Voids and pushes.** A player with no offensive snap is void. A player who took a snap and recorded nothing counts as zero. Pushes are left out.
- **Ranges.** A plain "was it inside" check reads too high for small counts such as touchdowns. The grader splits a result that sits on the edge of a range, so a correct forecast scores exactly 50% and 80%.
- **Significance.** All props from one game count as one draw, because they move together.
- **Seasons without lines.** 2021 to 2025 use made-up lines at each player's recent median. These are much easier to beat than a bookmaker's.

### The bar: the current model on 2026 DraftKings lines

| | Props | Brier, last line | Brier, opening line | Inside 50% | Inside 80% |
|---|---|---|---|---|---|
| `props-model.js` | 5,265 | 0.2645 | 0.2610 | 49.7% | 79.6% |
| The same, pulled toward the line | 5,265 | 0.2492 | 0.2491 | | |
| Always saying 50% | 5,265 | 0.2500 | 0.2500 | | |

This matches the 0.265 and 0.261 from Phase 0, which came from separate code. The small gain over 50% comes from overs winning only 46.5% of the time, not from knowing more than the book.

Lines moved toward the current model 1,662 times and away 1,215 times after opening. It knows something the opening line does not, but not enough to be right against it.

### The simulator so far, 2021 to 2023

Graded from the file written by the Phase 4 work, before any market anchoring, on 32,768 made-up lines:

- Brier 0.2226. 50.3% of results were inside the 50% range and 79.9% inside the 80% range.
- Seven of ten calibration buckets are within 3 points. The other three (10-20%, 70-80%, 80-90%) are off by 3 to 4.
- Passing stats have ranges that are a little narrow (75% inside the 80% range).

These are the seasons the settings were chosen on, so they flatter it. The test that counts is 2026 against real lines, next to `props-model.js`. It is in the Phase 5 section above.

### Two corrections, one switched on

| Correction | What it does | Evidence so far |
|---|---|---|
| Level and width | Bends each stat's distribution using earlier results | Brier 0.2226 to 0.2227, so no gain overall. It fixes the narrow ranges for attempts and completions and leaves one bucket off by more than 3 points |
| Pull toward the line | Learns how far to believe the model over the book, then slides the distribution | Takes the current model from 0.2645 to 0.2492 |

Both change the whole distribution, so the chart, the ranges and every alternate line stay consistent. Both learn only from weeks already finished.

The second one matters for the 3-point calibration target. At the book's own line, a model is calibrated only if its disagreements with the book are right as often as it says. The current model fails that in six of its seven buckets with 100 or more props, although its ranges are fine. The simulator turned out to have the same problem, so this correction is now on (see the Phase 5 section above). The first one stays off.

### Limits

- "Last" lines are probably closing lines, but some were updated after kickoff (see Phase 0). Results are given for opening lines too.
- One season of lines is thin for a single passing stat, at about 250 props.
- There are no prices, so the book's own Brier score and profit cannot be computed.

### Commands

```
python -m sim.calibrate.market                                  # share of our rating against the line
python -m sim.backtest.market --seasons 2025                    # replay a season, about 5 minutes on 4 cores
python -m sim.backtest.lines sim/cache/backtest/market/scores_market_*.parquet
python -m sim.backtest.props --old --trust-lines                # the current model
python -m sim.backtest.props new.parquet --against old          # a new model on the same props
python -m sim.backtest.record --props new.parquet --games ...   # the site's Track record file
```

## Phase 6: export and visuals (started early)

Built 2026-12-25 on made-up sample games, while Phases 4 and 5 were in progress. The Simulator tab is hooked into `template.html` the way Player Props is. **Its buttons stay hidden until `data/sim/index.json` lists real games,** so merging the code alone changes nothing visitors see.

### What was built

| Part | Where |
|---|---|
| File format | `sim/export/FORMAT.md` |
| Exporter | `sim/export/game.py`, `stats.py`, `replay.py` |
| Real games | `python -m sim.export 2026_17_BUF_NE` |
| Sample games and preview page | `sim/export/sample.py`, `preview.py` |
| Page | `sim-page.js`, `sim-page.css`, no framework and no dependence on the rest of the site |

| Visual | What it shows |
|---|---|
| Game | Chance of winning, margin against the spread, total against the line, score map, quarters, team totals, which players move together |
| Replay | Typical game, upset, shootout, blowout or random: field, drives, play feed, clock, win probability as it goes, box score so far. The next play to score sets off an animation, still for anyone who has motion turned off |
| Box score | Median, average or 25th to 75th percentile. Every player opens his chart |
| Player | Distribution with the line, any typed line, fair odds, other lines, projected snaps and reasons, how each input moved it |
| Why | Waterfall for the margin, the total or a player stat |
| Track record | Calibration, Brier score against the current model, ranges, line movement, weeks, games against the closing line |

### Checked

- **File size.** About 80 KB for the game file and 245 KB for 200 full replays, before compression. The Phase 0 worry that 200 replays would not fit is settled by packing each play into seven characters.
- **Box scores.** Players add up to their team in every sim. The page rebuilds each replay's box score from its plays, and a test compares all 200 with the exporter's own count.
- **Win probability** in the replay is fitted to the same game's sims. In every 10-point band it is within 2 points of what happened (within 4 in the last five minutes, by 20-point band). That test uses the sims it was fitted on.
- **Repeatable.** The same seed gives identical files.
- **Phone.** `sim/tests/phone.mjs` taps through every view at 320 and 390 pixels: nothing runs off the screen, no chart label is cut off, no button is under 43 pixels. It needs Playwright and is run by hand, not in GitHub Actions.
- **On the site.** In a scratch copy of the real site with a real game (GB at CHI), the tab, links, back button and reload work at 320, 390, 820 and 1200 pixels, and the other tabs still open. Without saved games, no simulator button shows. Checked again after the site's redesign, in the new type and colors, light and dark.

### Choices

- Each distribution keeps the exact count for every whole number, so the page can work out any line someone types.
- A player's numbers only count sims in which he plays, because a bet on someone who sits is void.
- Player stats with a book line go through the final correction in `sim/calibrate/trust.py`, which moves the counts themselves, so the chart, ranges, P(over) and other lines agree. The page says so, shows the simulator's own chance next to it, and gives the correction its own step on the Why panel. Corrected stats no longer add up to the team exactly. A run dated before the last game the correction was fitted on goes without it, so it can't look ahead.
- No book price is shown. The page gives fair odds and says why.
- Home is always blue and away always orange. Two teams' real colors are often too alike to tell apart; those stay on the badges.

### Not done

- For real games, the Why panel explains a single player only from "Today's players" on. Before that step the engine has no named players, so for them it shows what the betting line changed and no more. Those steps use 2,000 sims, not 10,000, so a small change can be noise, and players with under a 50% chance of playing get none.
- `record.json` comes from the backtest and does not exist yet.

## Phase 7, part: scheduled runs and weekly grading

Finished 2026-12-25 and switched on the same day, once the full Phase 5 test and the visuals were in. Moving the Player Props tab to the simulator is covered in its own section below.

### Turning it on

`LIVE = True` in `sim/plan.py` switches publishing on; `False` stops it. To stop it at once without a code change, set the repository variable `SIM_LIVE` to `false` (Settings > Secrets and variables > Actions > Variables).

### When games are simulated

| Run | Time | Games |
|---|---|---|
| Daily | 8:00 am Eastern | The next 7 days |
| Injury reports | 8:30 pm Eastern, Wednesday to Friday | The next 7 days |
| Pregame | 90 and 30 minutes before each kickoff | Games about to start |

The evening time follows the Phase 1 finding that 98 to 99% of final reports are in by 8 pm. If the inactive list is missing at 90 minutes, the run looks again every 10 minutes.

A week of 16 games at 10,000 sims takes under two minutes on GitHub's runner, inputs included. The job limit is six hours.

### Late starts

GitHub's documentation says scheduled runs can be delayed or dropped, and one here started about six hours late. So nothing relies on a start being on time:

- The workflow starts every hour, and also after the site's own update job. Each start works out which games have missed a planned time. Most find nothing and end within seconds.
- A run that sees a pregame time in the next 11 hours, or a daily or evening run in the next 5, waits for it, handing over to a new run before GitHub's six-hour limit. One start on the morning of a game day is enough, even for the night game.
- Missed starts are caught by a separate check, described under "Missed and failed runs" below. The risk is real: the site's update job is due every 4 hours, and after 02:07 UTC on 2026-12-25 no scheduled start had come by 07:20.
- A waiting run also does the daily and evening runs that come up while it waits. The first version did not, and the 8:00 am run on 2026-12-25 was missed that way.
- While it waits, it looks at the site's update job every half hour and starts it if its newest run is over 5 hours old. GitHub left a gap of 16 hours between scheduled starts on 2026-12-24 and 25. The job's own schedule is unchanged.
- After each pregame run it starts the first touchdown model too. That model had relied on GitHub's scheduled starts, and on its first day none came before the inactive list was out.

The waiting uses GitHub's free minutes for public repositories. On a Sunday it holds one machine for about 16 hours, mostly idle.

### Safeguards

- A result is thrown away if its game kicks off before it can be published.
- A game with fewer than six projected players on a team, or no quarterback, is not published.
- A game that fails is tried twice. The others still publish.
- Runs commit only files under `data/sim`. If the site's own update job pushes first, the commit is redone on top of it.
- Within 10 minutes of kickoff a run uses 1,000 sims instead of 10,000.

### Three gaps that backtests could not show

They affect only games that have not been played, and are fixed in `sim/ingest/live.py`.

- **Next week's rosters.** nflverse has no roster rows for a week until it begins. Games in week 17 came out with no players at all. The newest roster is now carried forward.
- **Inactives.** nflverse adds them after the game. ESPN lists them with the starting quarterback. In six week 15 games its list included every player nflverse later marked inactive. On 2026-12-25 both lists were complete 90 minutes before Green Bay at Chicago, the first game checked live, and no inactive player was projected. Until a list is out, the run uses injury reports alone.
- **Inactives, checked against a second page.** That first check looked only at players who should have been out. On 2026-12-25 ESPN's lists for three games named 55 players, and 11 of them played, among them Bears tight end Colston Loveland, who was left out of the last run. ESPN fixed the lists after kickoff. Its injury page had all 11 right, so a player on the list is now out only if that page has him as out, doubtful or on injured reserve. The page is read fresh in every run. The other 44 sat: 38 of them are on the page as out, and 6 (four backup quarterbacks, a tackle and running back MarShawn Lloyd) are not, so they would keep a small chance to play. Most names reach the page within a quarter of an hour of the teams' announcement, so the run 90 minutes before kickoff can miss some, and the run at 30 minutes picks them up. This rule was made on these same three games. If the page can't be read, the list is used as before.

- **Starting quarterbacks.** Until the inactive list is out, the roster file can point at the wrong starter. For week 16 it had Andy Dalton instead of Daniel Jones for Atlanta and Tyler Shough instead of Spencer Rattler for New Orleans. DraftKings lists passing lines for one quarterback per team, so he is now treated as the starter unless he is ruled out. If he can't be matched to a player on that team, the game is not simulated. This rule was added after looking at week 16 and has no backtest.

### Size

Replay files are about 240 KB, or 135 KB compressed, so they are written only from 36 hours before kickoff. Four days after a game its replay is deleted. The main file stays for grading.

### Weekly grading

`python -m sim.grade` reads the files the site published, so the record shows what people saw. It runs each day and acts once every game of a week has a result and snap counts, normally Wednesday.

- **Closing line value** uses the first line we published next to and our chance at that moment (`first.json` in each week's folder). Later runs have already seen the line move, and the backtest used news from after the opening lines were posted, so it stays empty until live weeks are graded.
- **Weeks 1 to 15 of 2026** come from the Phase 5 replay, marked as a backtest. Each week is corrected only by what earlier weeks showed. On the 5,265 props both models cover, the Brier score is 0.2474 against 0.2645 for `props-model.js`. Always saying 50% scores 0.2500, so the corrected chances are honest but rarely far from a coin flip.
- **The correction is refitted** in the same step, on the chances from before it was applied (`line.raw` in the game files) plus the replay. Fitting on corrected chances would shrink them again each week. On the replay alone it gives exactly the numbers in `sim/params/trust.json`.
- **Trial.** Week 15 was simulated as of 30 minutes before each kickoff and graded. This tests the tool, not the model: one week is far too few games to judge accuracy.

### Commands

```
python -m sim.live --all                  # simulate the coming week into sim/cache/out, publish nothing
python -m sim.live --games 2026_16_GB_CHI
python -m sim.grade --folder some/folder  # grade files published there
```

## Phase 7, part: Player Props tab uses the simulator

Built 2026-12-25. It changes only the NFL side of the tab.

### What changes

| Part of the tab | With a simulation | Without one |
|---|---|---|
| Projection, chance, fair price, alternate lines | From the game file's counts, pushes left out | `props-model.js`, as before |
| How we got it | The simulator's steps, middle half of results, expected snaps, reasons, who is out | As before |
| Track record, NFL | `data/sim/record.json` | The older model's scorecard |
| Hit rates, past results, matchups, injuries, NBA | Unchanged | Unchanged |

### When the older model is used

- The game has no file, or the file is broken, made up, in an unknown format, or more than 36 hours old.
- The simulator doesn't have a player DraftKings has a line for. If it left him out as injured, he gets no projection.

The board marks such players "season average" when other games are simulated.

### Choices

- The files already include the correction toward the book's line, so the tab doesn't correct again.
- If the simulation read a newer DraftKings line than the tab has saved, the tab uses the newer one. If DraftKings moves a line after the run, the chance is worked out at the new line from the same counts, which were pulled toward the old one. The page then shows the old line and says to trust the chance less until the next run.
- "Check news" appears when the simulator alone gave one side 85% or more at the book's line. In the 2026 replay it was right on about half of those 83 props.
- The board loads about 16 game files, roughly 0.5 MB compressed, only when someone picks NFL.

### Checked

- `node --test sim/tests/props.test.mjs` runs in GitHub Actions: chances, pushes, steps, old files and name matching.
- `sim/tests/props-phone.mjs` runs by hand with real simulations of week 16, at 320, 390 and 1200 pixels: board, player, typed line, track record, links, two broken games, and no simulations at all.
- The first published run has a simulated player for all 572 saved DraftKings lines in week 16.

## Follow-up: players coming off a short game

Finished 2026-12-25. The brief asks that players whose last game was under 40% of their usual snaps are projected no worse than players with full games. **The target is still missed for snaps and carries, and the evidence says it can't be met as written.** Nothing in the projections changes: the fixes tried did not improve the prop chances.

### Where the gap stands

Measured on the full Phase 5 replay, against players with a normal last game and the same projected number:

| | 2021 to 2023 | 2024 to 2026 |
|---|---|---|
| Snaps | 29% worse | 15% worse |
| Carries | 4% worse | 24% worse (86 players, range 2% to 48%) |
| Targets | 11% worse | 8% worse, within noise |
| Receptions, receiving yards | 0% to 2% worse, within noise | 2% to 3% worse, within noise |

### Why most of it is the situation, not the model

- **All of it is about snaps.** On 2021 to 2023, runners after a short game got 0.292 carries per snap against 0.290 projected, and targets per snap were 0.097 against 0.097. The six-snap game no longer hurts a player's rates.
- **Averages are close to right.** Across short-game players the snap share came in 0.8 points below the prediction. Running backs were 3 points below (163 cases), which was not corrected.
- **Other players whose role is in doubt are missed by a similar amount, without any short game.** On snaps, with the same matching:

| Group, none off a short game | 2021 to 2023 | 2024 to 2026 |
|---|---|---|
| Played far more than usual last game | 21% worse | 36% worse |
| Listed as questionable | 12% worse | 18% worse |
| Played clearly less, but not a short game | 10% worse | 8% worse |

- **Even a model that has seen the answers falls short.** Fitted directly on the 2021 to 2023 short games it is graded on, with every extra input below, the snap model closes about 40% of the gap in RMSE. That is an upper limit, not something a real forecast could reach.

### What was tried

Inputs for the snap model were chosen on 2021 to 2023 with a quick snaps-only replay, then checked in full replays. Negative is better.

| Change in snap miss (CRPS), snaps-only replay | Short game, 2021-23 | Short game, 2024-26 | Everyone else, 2021-23 | Everyone else, 2024-26 |
|---|---|---|---|---|
| Extra special teams work, or a short game in the season's last week | -1.5% | -0.3% (noise) | 0.0% | 0.0% |
| Playing time that opened up at the position since the last game | -0.2% (noise) | +0.3% (noise) | -0.7% | -0.5% |

- Being hurt in the last game (from the play descriptions), touching the ball only in the first half, a lopsided score and a teammate's return, each used only for short-game players, gave nothing reliable.
- **The first row did not hold up** on 2024 to 2026, so it is out.
- **The second row is real but is not used.** In the full replay it lowers the snap miss for all players by 0.3% to 0.5% (z of -5 and -9), and carries by 0.2%. It does nothing for short games, and nothing for the chances people bet on:

| Brier score of P(over) | Props | Now | With the input | z |
|---|---|---|---|---|
| 2026 DraftKings lines | 15,184 | 0.2545 | 0.2546 | +0.5 |
| Same, props `props-model.js` also covers | 5,265 | 0.2507 | 0.2515 | +2.1 |
| Made-up lines, 2024 to 2026 | 30,554 | 0.2214 | 0.2214 | -0.2 |
| Made-up lines, 2021 to 2023 | 32,768 | 0.2203 | 0.2202 | -0.9 |

### The target from now on

On 2026-12-25 Dean replaced the original target: ranges for short-game players should be honest, rather than as narrow as everyone else's. The new target was chosen after these results were known, so live weeks are its real test. The share of results inside the 80% range, for short-game players (goal: 77% to 83%):

| | 2021 to 2023 | 2024 to 2026 |
|---|---|---|
| Snaps | 74% | 80% |
| Targets | 79% | 81% |
| Receptions | 81% | 82% |
| Receiving yards | 81% | 81% |
| Carries | 75% | 78% |
| Rushing yards | 75% | 78% |

2024 to 2026 passes on all six. In 2021 to 2023 the ranges for snaps, carries and rushing yards were too narrow. The two rushing rows rest on fewer than 120 players each.

### Limits

- Several inputs were compared on about 690 short games, so small gains there can be luck. 2024 to 2026 was looked at for three versions here, on top of earlier looks.
- **Quarterbacks after a short game** were too high in 2024 to 2026 (201 passing yards against 145, 37 cases). The tuning seasons have only about 25 such cases and show no problem, so there was nothing to fit a fix on.

### Fixed along the way

`sim.backtest.players` graded games of a week still under way as zeros for everyone, once one game of that week was final. It now grades only games with snap counts. The tables above and in Phase 5 were not affected.

```
python -m sim.backtest.partial <players file>    # the test, now with the comparison groups
```

## Running a game yourself

Built 2026-12-25. Every game has a **Your run** view: a visitor plays the game once and gets a score, box score and replay of their own, or plays 1,000 games and compares them with the published run. It runs in the browser, so it needs no server and costs nothing.

- `sim-engine.js` is a second copy of the engine, in JavaScript. Drawing from the 200 stored games would have been simpler, but visitors would soon see repeats.
- **It matches the Python engine.** Packers at Bears, 60,000 browser games against 30,000 engine games with the same inputs: 361 averages (scores, plays by kind, clock, every player's stats) differ by no more than luck (spread of z 0.94, largest 2.6). Average score 25.5 to 21.8 against 25.6 to 22.0.
- `sim/tests/test_rerun.py` repeats that comparison on made-up teams, in regular season and playoff rules. An engine change that is not copied over should fail it.
- One game takes under 0.1 s and 1,000 about 0.6 s on the test machine. The extra download is about 48 KB, once, when a visitor first runs a game.
- Games simulated before this was added show no button until their next run.

## Simulator against the odds

Built 2026-12-25. The page of each simulated game that hasn't started compares the book's spread, moneyline and total with the simulator, and links to the full simulation. The chances come from the game file's margin and total counts at the book's current number (`edges()` in `sim-page.js`).

**These edges are not proven.** At closing prices, over 1,584 games from 2021 to 2026, taking every bet the simulator expected to gain on, with the late-lead fix described below:

| | Bets | Won, lost, pushed | Expected per $1 | Real per $1 | 95% range |
|---|---|---|---|---|---|
| Spread | 756 | 370-366-20 | +3.1¢ | −1.8¢ | −8.7¢ to +5.0¢ |
| Moneyline | 848 | 330-515-3 | +5.0¢ | +1.6¢ | −8.2¢ to +11.3¢ |
| Total | 738 | 348-383-7 | +2.7¢ | −7.4¢ | −14.4¢ to −0.5¢ |

- Before the fix the same test gave −5.0¢, −3.5¢ and −5.7¢. The moneyline gain is well within luck, and the fix was fitted on three of these seasons.
- So the page puts this result above the table and highlights no bet. It names a bet only when the gain is bigger than the luck in the number of sims.
- If the line has moved since the run, the gap may only be the move. The page says so and names no bet on it. A moved spread counts for the moneyline too.
- The replay used 1,000 sims a game against 10,000 live, so more of its small edges are chance. The 2024 and 2025 games were replayed without weather, because the free weather service had reached its limit. After the fix every season was replayed that way.

```
python -m sim.backtest.edges <score files> --out data/sim/edges.json
node sim/tests/odds-phone.mjs
```

## Late leads

Built 2026-12-25. The simulator gave underdogs too good a chance to win: 35.5% on average, when the moneyline said 33.7% and 33.3% won.

**Cause.** Simulated margins spread too widely around the line, and nearly all of that came from the fourth quarter. In real games the team that trails after three quarters wins back about 0.12 points of margin for each point it is behind (2020 −0.135, 2021 to 2023 −0.124, 2024 to 2026 −0.132). In the simulator it won back 0.01. Through three quarters its margins were close to real ones.

**Fix.** From the fourth quarter on, each point of lead takes a little quality off the leading offense and adds the same to the trailing one, in the mix that separates good offenses from bad (`PULL` in `sim/engine/game.py`). It stops growing at 16 points, because real games show no more than that beyond a two-score lead. Its size, 0.44, was fitted to the real fourth quarter of 2021 to 2023.

| | 2021 to 2023, before | after | 2024 and 2025, before | after | 2026, before | after |
|---|---|---|---|---|---|---|
| Underdog's chance (moneyline) | 35.7% (33.9%) | 34.3% | 35.4% (33.7%) | 33.9% | 35.1% (33.4%) | 33.9% |
| Win Brier (moneyline) | 0.2163 (0.2155) | 0.2153 | 0.2079 (0.2061) | 0.2065 | 0.2148 (0.2125) | 0.2107 (0.2119) |
| Margins inside the 50% range | 58.1% | 52.2% | 57.2% | 52.2% | 55.0% | 53.4% |
| Margins inside the 80% range | 84.3% | 80.5% | 82.6% | 78.8% | 83.7% | 80.6% |
| Margin CRPS | 7.163 | 7.109 | 6.993 | 6.977 | 6.755 | 6.665 |

- 2026 after the fix has one more game than before, so its two moneyline scores differ.
- **Average margins and totals did not move.** Each game is still aimed at the line.
- **Players did not get better or worse.** Across 13 stats the CRPS moved by 0.3% at most, and every 80% range still holds 77% to 83%.
- This does not beat the moneyline. It brings the simulator level with it.
- Games still end within 3 points a little too rarely: about 21% of sims against 25% of real games.
- "Before" for 2021 to 2023 and 2026 used weather and "after" did not, because the free weather service had reached its limit. For 2024 and 2025 neither did.
- The Track record page still shows games graded with the earlier engine.

```
python -m sim.backtest.leads      # about 3 minutes; prints the pull that fits
```

## Best plays

Built 2026-12-25 at Dean's request. The Simulator tab has a Best plays page for each league with three lists for one day: players projected at least 10% over their season average, projected leaders by stat, and the props where the simulator is furthest from the book. The first list also replaced "What moves together" on game pages.

**Why that section went.** Its link was measured over every sim, but "Both" counted only sims in which both men played. So a starter and his own backup came out as a strong pair (Jordan Love and Tyrod Taylor, −0.42) although the backup plays in 11% of sims.

**Own numbers.** All three lists use the simulator's projection before the pull toward the book. With the pulled numbers, the same player could lead the above-average list and the unders at once.

**Replay of 2026-27** (`sim/backtest/plays.py`, `nba/plays.py`):

| | NFL | NBA |
|---|---|---|
| Players 10% over their average: beat that average | 55% (others 37%) | 57% (others 40%) |
| The same players: went over the book's line | 48.4% (every listed player 47.8%) | 49.7% (49.2%) |
| Ten biggest gaps a day: won | 56.8% of 500 (unders 61%, overs 44%) | 51.0% of 400 |
| Return per $1 | Not known: no free source has NFL prop prices | −3.4¢, range −12.8 to +5.9 |

- The first list finds players set for more than usual, but the line already knows.
- The NFL gap result is above the 52.4% that −110 needs. It is not proof: 2026 had been looked at before, most winners were unders, and unders often cost more than −110.
- The page states these results next to the lists and calls no bet a pick.

## American odds in the betting tables

Built 2026-12-25. Betting tables show a price instead of a chance, for the NFL and the NBA.

- **Bet at** is the worst American odds that break even. `betAt(win, lose)` in `sim-page.js` is the only conversion; `firsttd-page.js` uses it too. It rounds toward the better price (55% is −122, 45% is +123), and what is left over from `win + lose` is a push.
- **Which chance it uses.** Player props use the corrected chance when the run has one (`meta.trust`) and the prop has a line. Spreads, totals, winners and first touchdowns have no corrected chance, so they use the simulator's own, and the page says so.
- **Best plays keeps its order.** The list is still ranked by the simulator's own gap to the book, because that is the rule `sim/backtest/plays.py` tested. Its prices come from the corrected chance, so a bet high on the list can lose money at the book's price.
- **NFL game pages show no edge** on spreads, totals or moneylines, at Dean's choice the same day: only the simulated score and the book's lines and prices. NBA game pages still show Bet at and Per $1.
- **Per $1** replaces the edge in percentage points. It is blank without a book price.

## Injury steps 1 to 4

Built and tested 2026-12-25. Dean approved the first four injury steps of the improvement plan: each ships only if it passes its test. **Step 1 ships. Steps 2 to 4 did not pass. One lead found on the way, on running back carries, passed its own test and ships too.**

The pass mark, set before testing, for the players each step is about: the miss drops by at least 1% and more than two standard errors, it also drops on 2024 to 2026, 77% to 83% of results land inside the 80% range, and the chances at a line get no worse. Choices were made on 2021 to 2023, leaving one season out at a time. "Miss" is the gap between the whole simulated range and what happened (CRPS). Negative is better.

**Step 1, fresh news: live (PR 48).** Until a club's final report, a player who missed practice had no status, and the model read that as almost certain to play. On December 25 the site gave Bijan Robinson 98% and Drake London over 99% while ESPN had both out. Runs now use ESPN's feed when it is newer, and both are under 1%. ESPN's past news was never saved, so this can't be tested on old seasons. The test is whether every evening run in the next two weeks holds that day's report.

**Step 2, absence record.** Built from the weekly rosters: games missed, injured reserve or not, and which game back it is. It finds returns from injured reserve that the model's "missed the last game" flag skips. Correcting that flag alone changed the snap miss by 0.0% for everyone and -0.3% for players who had missed two or more games, so it was not added.

**Step 3, return curve: failed.** On the snap model alone, 2021 to 2023:

| Change | First game back (709) | Missed 2 or more (348) | From injured reserve (227) |
|---|---|---|---|
| Expected snaps by games missed and injured reserve | +1.1% | +2.0% | +3.1% |
| The same, plus how far his last game was from usual | +0.1% | +0.1% | +0.6% |
| Wider ranges only | +0.8% | +1.0% | +1.2% |

None helps. The real fault is that snap ranges are too narrow in the first game back: 73% of results land inside the 80% range. Widening them brings that to 80%, but costs as much accuracy as it gains.

**Step 4, who gains: failed.** Two parts were tested.

1. *What usually happens.* The snap model learned who gains when a regular is newly missing, with wider ranges for those teammates. On its own it cut their snap miss by 1.4% (z -2.3) on 2021 to 2023 and 0.5% (z -0.9) on 2024 to 2026, where the ranges came out too wide (85%). In full simulations of 2021 to 2023 the gain was gone:

| Full replay, 2021 to 2023 | Teammates of a newly missing regular | Everyone |
|---|---|---|
| Snaps | 0.0% | -0.2% |
| Targets, catches, carries and yards together | +0.2% (z 0.8) | -0.15% (z -2.9) |
| Chances at made-up lines (Brier score) | 0.2194 to 0.2201, no real change | 0.2206 to 0.2203 (z -2.5) |

   The simulator always puts a full set of players on the field, so a missing player's snaps already go to his teammates, and the average is already right. The replay of 2024 to 2026 was stopped, because the step had already failed.

2. *The team's own games without him.* How teammates did in earlier games without the same player looked useful at first (3.9% less squared miss on carries). It adds nothing (between -0.6% and +0.3%) once the player's own recent games are counted.

**One lead, tested on its own: passed, and live from the evening of December 25 at Dean's choice (PR 51).** While a regular is out, a running back's recent part of his team's running back carries says more than the model lets it. The test moves his expected part by 0.47 times how far his recent parts were from what was expected (half-life 3 games, this season only), only in games where a regular back, receiver or tight end is out. Each tuning season used a number fitted on the other two. The pass mark was written before the replay.

| Running backs with a regular out | 2021 to 2023 | 2024 to 2026 |
|---|---|---|
| Miss on carries | -2.8% (z -4.7) | -1.6% (z -3.1) |
| Miss on rushing yards | -1.7% (z -4.2) | -0.8% (z -2.2) |
| Inside the 80% range, carries and rushing yards | 80%, 79% | 81%, 80% |
| Brier score, made-up lines, carries | 0.2064 to 0.1985 | 0.2014 to 0.1976 |
| Brier score, made-up lines, rushing yards | 0.2166 to 0.2120 | 0.2226, unchanged |
| Brier score, 2026 real lines, all their props | | 0.2548 to 0.2522 (z -1.9) |

- 2024 to 2026 had been looked at with a close version first, and the lead came out of about 40 comparisons, so live weeks are the real test.
- For all players, rushing yards chances on 2024 to 2026's made-up lines were 0.0004 worse (z 0.7), which is within chance.
- Simulated scores do not move. The other players in the same games change by no more than players in games the change does not touch.
- A Brier score above 0.25 on real lines is still worse than a coin flip before the correction toward the book, so this is no edge.

Files to repeat this are in `/mnt/project-files/sim-backtest/injuries-step4/`.

## Missed and failed runs, forecasts and the game record

Built 2026-12-25. Nothing here changes how the model works.

### Missed and failed runs

On December 25 about 3 of 14 hourly starts arrived. That evening nothing was waiting for the 8:30 pm run, because the last run had ended at 7:45 with the next kickoff too far away. It was started by hand.

**Fewer lost starts.**

- A run now also waits for a daily or evening run in the next 5 hours, not only for pregame times.
- `watch-runs.yml` runs `sim/watch.py` every 15 minutes, after every other job, and every half hour from inside a waiting NFL or NBA run. If something is due and nothing is running, it starts it. The last two don't depend on GitHub's timer.
- A failed download no longer ends a waiting run, and a run that fails still starts the next one. An NFL run hands over to a fresh one when the code changes, as NBA runs already did.
- Grading has three starts a day instead of one.

**Alerts.** The check compares what was published with what was planned, so it does not matter why a run is missing. While anything is wrong it keeps one GitHub issue open, labeled `run-alert` and assigned to the owner, which GitHub emails. A comment is added only for a new problem, and the issue closes itself. It lists:

| Problem | When |
|---|---|
| A daily, evening or pregame run is not out | 90, 60 or 15 minutes after its time |
| An NFL game kicked off without a pregame run or inactive list | For 36 hours |
| An NBA game has no run from its last 3 hours | From 2 hours 15 minutes before the tip |
| A failed run of any job | For 24 hours |
| No good site update for 9 hours, or first touchdown or tennis update for 30 | Until the next good one |

A game that fails twice now also turns its run red. Before, it ended as a success.

If GitHub's timer fails for hours with no run waiting, the check is late too. Only a timer outside GitHub removes that risk.

### Forecasts

Each run asked the weather service for every 2026 game already played, 66 of its 89 requests on December 25, and a coming game never uses those. Runs now ask for coming games only. If the service still doesn't answer, the game keeps the forecast it was last published with. The page says when a forecast is from, and when it is the last one we could get. Before, the game silently went back to the usual weather for the place and month.

### The game record

`record.json` was built before the late leads fix. Weeks 1 to 15 were replayed on the current engine, with weather and 1,000 sims a game as before.

| 2026, weeks 1 to 15 | Before | Now | Closing line |
|---|---|---|---|
| Margin miss | 9.36 | 9.33 | 9.34 |
| Total miss | 10.45 | 10.46 | 10.39 |
| Win chance, Brier score | 0.2148 | 0.2112 | 0.2125 |
| Against the spread | 109-103-7 | 118-99-7 | |
| Totals | 104-116 | 103-117 | |
| Props, Brier score (5,265) | 0.2474 | 0.2474 | |

These are still replays of a season that has been looked at many times. 118-99 is within luck, and the simulator is aimed at the closing line, so none of this is an edge.

**The correction toward the book.** Refitted on the new replay it is 0.242 (95% range 0.15 to 0.34), against 0.245 in use. A chance would move by 0.1 points on average and 0.3 at most. It was not switched: the weekly check in `picks/refit.py` decides that on live games.

## Injury steps 5 to 8

Tested 2026-12-26. **None passed, so nothing changes.** This was a test only.

Each idea was a correction to the full replay's own projections (with the running back carries change), fitted on two of the seasons 2021 to 2023 and scored on the third. To earn a new full replay, it had to cut the squared miss of the players it affects by at least 1% and by more than two standard errors. The marks were written before any result was seen. As nothing passed, 2024 to 2026 was not looked at. Negative is better.

| Step | Ideas tried | Best result |
|---|---|---|
| 5. First game without him, against the 2nd and 3rd, and later ones | Missing backs, receivers, tight ends, linemen and defenders, on teammates' or opponents' stats | 0.0% (targets of receivers and tight ends) |
| 6. How good the missing lineman or defender is | His snaps, seasons in the league, draft position and contract; the first three for his likely replacement | -0.2% (z -0.8) |
| 7. Two or more out at once | Backs, receivers and tight ends; linemen; three or more defenders | -0.8% (z -1.7), backs' carries, 587 games |
| 8a. Injury type and the chance to play | Hamstring, ankle, knee, concussion | -0.2% log loss (z -0.8) |
| 8b. Injury type and output when questionable or just back | The same four | -2.1% (z -0.7), backs' rushing yards, 290 games |

- **Step 5.** Projections were not further off in the first game without a player than in later ones, so there is no sign that long absences are counted twice.
- **Step 6.** Contracts came from the free nflverse file, and only deals signed in an earlier season were used. No free source grades linemen or defenders by week, so a real quality effect could still exist that these stand-ins miss.
- **Step 7.** With two linemen out, backs ran for about 11% less than projected (z -2.2), but the size differed too much between seasons to improve the projection. Worth another look with more seasons.
- **Step 8.** The groups are small, so only large effects would show. Practice trend through the week still can't be tested: free past data keeps only the final status. Daily changes have been saved since December 25, so it can be tested after a season.

82 comparisons were made. The scripts are `g1.py`, `g2.py` and `s58.py`, next to the marks in `/mnt/project-files/sim-backtest/injuries-step4/`.

## A correction and a range width for each prop type

Tested 2026-12-26. **Nothing changes on the site.** The separate correction missed its mark. One range width passed, but for a stat the site doesn't show. The marks were written before scoring.

### A separate correction for each stat

Today one correction covers every prop. The test gave each stat its own, pulled toward the shared one by as much as past weeks said the stats really differ. Weeks 5 to 15 of 2026 were each scored with numbers fitted on earlier weeks only, against the shared correction fitted the same way: 11,046 props with real lines.

| Mark | Needed | Result |
|---|---|---|
| Brier score, all props | Better by more than 2 standard errors | 0.24882 to 0.24863, 1.9 standard errors. **Missed** |
| No stat with 300 props clearly worse | None worse by more than 2 | Met |
| Bets put at 52.4% or better | Win at least as often | 54.4% both ways, on 6,982 bets against 6,817. Met |

- **Nearly all of the gain is passing touchdowns.** Without them the gain is 0.00002 (0.5 standard errors). This split was made after seeing the result. The passing touchdown line is almost always 0.5, 1.5 or 2.5, and the book sets the odds instead of moving the line. The simulator can beat "even chance" there without knowing anything the odds don't. We have no odds to check that.
- **The differences seen earlier are mostly noise.** Trust alone was 0.38 for receptions, -0.13 for attempts and 0.11 for completions, but the last two are uncertain by about 0.4 either way. After the pull they are 0.35, 0.09 and 0.18.
- **It doesn't remove false edges.** Slightly more props pass 52.4%, not fewer.
- **Same method, made-up lines, 2022 to 2026:** no gain on 52,625 props (0.7 standard errors). That says nothing about the book.
- **2026 isn't a clean test.** It prompted the idea and has been looked at many times.
- **The weekly check could rarely approve this.** It gives a new version four weeks, about 4,000 props. A gain this size would be about 1.2 standard errors by then, and it asks for 2.5.

### A range width for each stat

Each stat's distribution was stretched or narrowed, leaving the chance at the book's line alone. Widths were fitted on 2021 to 2023, scoring each season with the other two, then checked on 2024 to 2026 and on 2026 players with a real line. Share of results inside the 80% range, on the players people bet on:

| Stat | 2021-23 | 2024-26 | 2026, real lines | Verdict |
|---|---|---|---|---|
| Longest completion | 74.8 to 79.4 | 73.8 to 78.1 | 74.3 to 79.8 | **Passed**: 13% wider |
| Pass attempts | 76.5 to 81.3 | 74.0 to 79.2 | 82.1 to 85.7 | Failed: average miss (CRPS) got worse in 2021-23, and too wide on real lines |
| Completions | 76.7 to 81.0 | 74.3 to 78.7 | 80.3 to 84.4 | Failed the same way |
| Rushing attempts | 80.8 to 80.2 | 82.5 to 82.0 | 86.5 to 86.0 | Failed: no gain in 2021-23 |

The other 11 failed too.

- **Longest completion isn't published.** The site shows longest catch and longest rush only, so there is nothing to widen. If it is ever added, stretch it by 0.886 (`Recalibration(0, 0.886)`).
- **Rushing attempts are only too wide for players with a real line** (86.5%), not for all regular runners (82.5%). One width for the stat can't fix that.
- **A width applied before the correction would be the same as a different trust at the book's line,** so width can't improve the chances we price.
- The first run of the width test had a scoring bug that hid gains from widening. It was fixed without touching the marks. Before the fix, longest completion failed and receiving yards passed.

The marks and scripts are in `/mnt/project-files/sim-backtest/per-stat/`.

## A more flexible playing-time model for uncertain roles

Tested 2026-12-26. **Missed its mark, so nothing changes on the site.** It predicts snaps better, but too little of that reaches the numbers people bet on. The mark was written before any result.

**What was tested.** Small boosted trees on top of today's snap formula, using inputs the simulator already has. It was judged on backs, receivers and tight ends who were listed as questionable, or who played at least 25 points more of the snaps than usual last game. Nobody off a short game was included.

**First gate, snaps only, 2021 to 2023: passed.** Trained on earlier weeks only, with teams filled to a full set of players as the simulator does. Eleven versions were compared: five new ways to set the expected share, each with and without a wider spread for these players, and today's formula with the wider spread. The best cut the snap miss by 1.9% (z -5.1).

**Second gate, full replay, 2021 to 2023: failed.**

| Mark, for these players unless noted | Needed | Result |
|---|---|---|
| Miss on snaps | At least 1% less, by more than 2 standard errors | -1.7% (z -5.0). Met |
| Miss on targets, catches, receiving yards, carries and rushing yards together | Less by more than 2 standard errors | -0.25% (z -1.3). **Missed** |
| Chances at a line (Brier, made-up lines) | No worse, for them and for everyone | 0.21433 to 0.21421 (z -0.2); everyone 0.21980 to 0.21958 (z -1.3). Met |
| Other players | Not worse | -0.9% on snaps, -0.18% on betting stats. Met |
| Results inside the 80% range | 77% to 83%, or no further out than today | Snaps 75.0% to 76.1%, the rest 79% to 81%. Met |

2024 to 2026 was not run, because the test had already failed.

| Miss, new against today | Snaps | Targets | Receiving yards | Carries | Rushing yards |
|---|---|---|---|---|---|
| Questionable | -0.4% | -0.1% | 0.0% | +1.1% | +0.8% |
| Role just jumped | -2.7% | -0.9% | -0.8% | +0.5% | +0.7% |

- **Questionable players: no gain.** Nothing the simulator knows separates those who will play a normal game from those who won't.
- **A jump in playing time: a small gain for receivers' snaps and targets.** Carries got slightly worse in all three seasons, within noise.
- **Not judged, seen afterward:** the betting stats improved a little for everyone (-0.22%, z -3.8) and more after a short game (-1.2%, z -3.3, about 100 to 400 players a stat). The chances at a line barely moved. This would need its own mark, and the gain is too small to expect better picks.

The mark, scripts, code change and replay are in `/mnt/project-files/sim-backtest/uncertain-roles/`. The replay baseline is `injuries-step4/rb-carries/`, which used a carries pull of 0.47, 0.39 and 0.53 for 2021, 2022 and 2023.

## How they play: team profiles on game pages

Built 2026-12-26. Reading material only: `sim/export/profile.py` writes it, the page shows it, and no model reads it. It exists because matching styles and defense by position failed as model inputs (see "Scheme matchups").

**Do these numbers last?** Correlation across the 32 teams between weeks 1 to 9 and weeks 10 to 18, average of 2022 to 2025. 1 means the same order in both halves, 0 means no link.

| Offense | | Defense | |
|---|---|---|---|
| Seconds between snaps | 0.66 | Blitzes | 0.68 |
| Yards per pass play | 0.61 | Yards per run | 0.31 |
| Play action | 0.50 | Yards to tight ends | 0.23 |
| Sacked | 0.49 | Yards to running backs | 0.23 |
| Deep throws | 0.48 | Deep throws faced | 0.22 |
| Points | 0.48 | Yards per pass play | 0.21 |
| Pass plays, close games | 0.46 | Points | 0.16 |
| Yards per run | 0.28 | Yards to wide receivers | 0.13 |
| | | Sacks | 0.04 |

So the page says that an offense's habits often lasted and that what a defense gave up mostly didn't. Each correlation rests on 32 teams a season and moves by 0.2 or more between seasons.

## Late-game scoring

Tested 2026-12-26. **Missed its mark, so nothing changes on the site.** The simulator now has a known list of ways its last five minutes differ from real football, and fixing them made endings look more real. It did not make spreads, winners or props better. The mark was written before any change was built.

### What was wrong

From real games of 2015 to 2023:

- **Too few games decided by 3.** Tied with 2:00 left, 81% of real games end 3 apart, against 52% in the simulator. In range and needing only a field goal, real teams run, kneel, drain the clock and kick. The simulator kept playing for touchdowns, and tied teams outside that range didn't hurry.
- **Late first-half field goals.** Three causes: the clock ran out on teams already in range, teams went for it on fourth down in range 26% of the time against about 10%, and a penalty in the last 6 seconds often ended the half.
- **Third-quarter points: no fault found.** 4.54 a team against 4.49 in the replay. The 0.17 gap seen earlier on 2024 to 2026 was not replayed here.
- **Fourth-quarter points:** 6.42 against 6.33 in the replay, also within luck. The 6.87 against 6.57 seen on 2026 was not replayed here.

### Three changes

A: clock, fourth downs, kicks and penalties at the end of a half. B: playing for a winning field goal, tied or down 1 or 2. C: kneeling with a lead only when real teams do. Each alone, in a quicker run that was not aimed at the line again:

| | Now | A | B | C | All three | Real |
|---|---|---|---|---|---|---|
| Decided by exactly 3 | 11.8% | 12.0% | 12.4% | 11.7% | 12.6% | 14.8% |
| Within 3 | 20.7% | 20.9% | 22.2% | 20.6% | 22.0% | 25.0% |
| Field goal tries, last 40 s of the half, per team | 0.183 | 0.205 | 0.185 | 0.184 | 0.206 | 0.233 |

C did almost nothing. Only the three together had a full replay, so A and B alone were not checked for harm to other numbers.

### Full replay of all three, 815 games, 2021 to 2023

| Mark | Needed | Result |
|---|---|---|
| Decided by 3, and within 3 | Gap at least halved | 11.8% to 12.5% (real 14.8%), 20.8% to 21.9% (real 25.0%). About a quarter closed. **Missed** |
| Chance given to the exact margin that happened | Better by more than 2 standard errors | 1.0% better (z -2.3). Met |
| Late first-half field goal tries | Gap at least halved | 0.184 to 0.205 (real 0.233). 43% closed. **Missed** |
| Fourth-quarter points | Gap at least halved | 6.42 to 6.41 (real 6.33). **Missed**, though the gap was within luck to begin with |
| Nothing else worse by more than 2 standard errors | | Met: margin miss 0.0%, total miss -0.3% (z -1.8), win Brier 0.2141 to 0.2152 (z +1.6, the wrong way), betting stats and snaps 0.0%, made-up lines 0.2199 to 0.2198 (z -0.6) |
| Engine tolerances | All ten | Met |

2024 to 2026 was not run, because the test had already failed.

**Is it worth it? No.**

- Chances at spreads of 2.5 and 3.5, where it should have helped most, did not improve: Brier 0.2082 to 0.2087 (z +1.0).
- Made field goals per team, the base of kicker props, improved by 0.4% (z -2.5). That is too small to matter for a bet.
- Overtime moved the wrong way: 5.7% of games to 4.6%, against a real 6.6%.
- Prop chances moved by no more than two runs of the same engine would.

### For whoever tries next

- About half of what is left of the 3-point gap comes from before the two-minute mark: simulated games are tied or 3 apart a little too rarely by then. The rest is still in the last two minutes.
- Real overtime in 2021 to 2024 used the old rules, under which a first-drive touchdown won by 6. The engine plays today's rules, so a small part of the gap can't close.
- The changes went through about ten rounds of adjusting on 2021 to 2023, so even these gains are on the kind side.
- Both engines were given plays from 2015 to 2019 when fitting, because the new tables use seven seasons and the store starts in 2020.
- The change was not copied to `sim-engine.js`, since it isn't shipping. That is needed before it ever could.

The mark, scripts, engine change and both replays are in `/mnt/project-files/sim-backtest/late-game/`.

## Props the book reprices

Built 2026-12-26 at Dean's choice, after a review of where the simulator adds anything to the book's line.

**The finding.** On catches, passing touchdowns and interceptions the book often changes the price instead of the line, and no free source has NFL prop prices. Nearly all of the simulator's apparent edge was there. Every week from week 5 was scored with a correction fitted on earlier weeks, against a flat lean for each stat. The two groups were chosen after a first look at the results, and 2026 has been graded many times, so this is a lead and not proof.

| 2026, last lines | Props | Simulator's gain in Brier | Share of its disagreement worth believing |
|---|---|---|---|
| Catches, passing touchdowns, interceptions | 3,050 | -0.0034 (z -3.9) | 0.47 |
| All other props | 7,996 | -0.0001 (z -0.4) | 0.15 |

A side that wins 60% of the time is no edge if it costs -160.

**What changed**
- Those three stats get no place on the day's ten or a game's top props until they have a price. They are still simulated, saved and graded (`sim/priced.py`).
- One correction became two: 0.42 for those three, 0.15 for the rest (0.245 for all before). The weekly refit fits and judges both together.

**What it did to the numbers**

| | Before | After |
|---|---|---|
| Ten biggest gaps a day, replayed: won | 56.8% of 500 | 55.0% of 500 (unders 59.3%, overs 42.5%) |
| Brier, all props, weeks 5 to 16 | 0.24882 | 0.24860 (z -1.9) |
| The three stats | 0.24680 | 0.24591 (z -2.1) |
| All other props | 0.24949 | 0.24948 (z -0.1) |

- The lists look worse in the replay, as they should: the easy wins without a price are gone. 55.0% is still not proof of profit, because prices are unknown here too.
- The gain from splitting is below the bar the weekly refit uses (2.5 standard errors on later games), so this switch was made by hand and is logged that way in `data/picks/nfl/versions.jsonl`.
- An earlier test of a correction for every single stat missed its mark. This is one split, with a reason behind it.
- The Track record page still shows the replayed weeks with the single correction. Live weeks use whatever each pick was published with.

## Blending in a second model of who gets the ball, and pass lean after a quarterback change

Tested 2026-12-26. The marks were written before any result, in `/mnt/project-files/sim-backtest/blend/pass-marks.md`. The baseline is `injuries-step4/rb-carries/`. Negative is better.

### The blend: passed, so it ships

The harsh review found that averaging the engine with a simpler model for each stat came closer than either. Averaging finished projections would break team totals, the links between players and the visitors' own re-run. So the second model (`sim/models/split.py`, boosted trees) predicts only each back's, receiver's and tight end's part of his team's targets and carries. Half of the engine's expected part now comes from it. The game is then played as before, so every total still adds up. Projected playing time does not change.

In the test, the trees were trained only on seasons before the one being scored. The weight is a plain half, not a fitted number.

| Mark | Needed | Result |
|---|---|---|
| Miss on targets, catches, receiving yards, carries and rushing yards together, 2021-23 | At least 0.5% less, z -2.5 | -0.54% (z -6.3), just over the line. Met |
| None of the five worse, 2021-23 | By more than 1 standard error | All five better. Met |
| The same, 2024-25 and 2026 each | Less; together z -2 | -0.68% and -0.64%; together -0.67% (z -7.9). Met |
| Results inside the 80% range | 77% to 83% | 79.7% to 82.8%. Met |
| Chances at a line (Brier) | No worse | Made-up lines 0.21980 to 0.21909 in 2021-23 and 0.22118 to 0.21982 in 2024-26. Real 2026 lines 0.25443 to 0.25382 (z -1.7). Met |
| Quarterback stats and team scores | No worse by more than 2 standard errors | Largest is home scores in 2026, +0.58% (z 1.5). Met |
| Visitors' re-run, and a run before the inactive list | Work | Met |

| Miss, new against old | Targets | Catches | Receiving yards | Carries | Rushing yards |
|---|---|---|---|---|---|
| 2021-23 | -0.7% | -0.6% | -0.4% | -0.5% | -0.1% |
| 2024-26 | -0.8% | -0.7% | -0.6% | -0.9% | -0.4% |

- **It makes projections a little sharper. It does not show better bets.** After the correction toward the book, 2026's real lines moved from 0.24622 to 0.24600 (z -0.8) for catches, passing touchdowns and interceptions, and from 0.24907 to 0.24910 (z 0.4) for everything else.
- **Changes are small.** For players projected for 30 or more receiving yards, the average change is 2 yards.
- **2024 to 2026 has been seen many times,** so live weeks are the real test.
- **The correction is unchanged.** Refitted on the new projections, trust would be 0.45 instead of 0.41 for the first group and 0.16 either way for the rest. `trust.json` and `data/sim/backtest/props-2026.parquet` stay as they are, and the weekly rule decides.
- **The live model trains on slightly more than the test did,** because it also sees this season's finished games. For one 2025 game its predictions matched the test's closely (correlation above 0.99).
- **It needs one new free package, LightGBM,** in `sim/requirements.txt`, and adds a few seconds per game. `TREE_PART = 0` in `sim/models/usage.py` takes it out of the projections.

### Pass lean after a quarterback change: failed, so nothing ships

**First gate: passed.** In the first game after an in-season change of starter, teams passed less than the engine's team numbers expected: -0.142 on the logit scale in 2021-23 (188 team games, z -4.7) and -0.121 in 2016-20 (220 team games, z -3.9), seasons nobody had used for this.

**Second gate, full replay, 2021-23: failed.** Lowering the lean made projections no better on the teams that changed.

| Miss, new against old | 2021 | 2022 | 2023 | Together | Needed |
|---|---|---|---|---|---|
| Starter's attempts and backs' carries | +2.1% | -1.4% | +0.5% | +0.3% (z 0.5) | -0.5%, z -2 |

The average did improve: attempts went from 1.6 too many to 0.1. But the misses on single games are far larger than that, and the shift made as many of them worse as better. The habit is real and too small to help. 2024 to 2026 was not run.

Scripts, both replays and the quarterback patch are in `/mnt/project-files/sim-backtest/blend/`. The blend's replay is the baseline for later tests once it is live.

## DraftKings prices on NFL player props

ESPN has lines for NFL props but no prices. `sim/prices.py` buys them from The Odds API on Dean's free account: 500 credits a month, one credit per market per game.

- **When.** Each game gets a final look in the last run before kickoff, and an early one up to 36 hours before while credits allow. The early look is skipped first.
- **What.** Up to nine markets, most wanted first: catches, passing touchdowns, interceptions, receiving yards, rushing yards, passing yards, carries, completions, attempts. A full month of games leaves about six per game.
- **Limits.** The last 50 credits are never spent, one run spends at most 150, and a failed request isn't repeated. What is left comes from the service's own count in every answer.
- **Matching.** A price shows only when it is for the line we show. ESPN has no interception lines, so those come from the same source.
- **Unchanged.** The simulation, the correction and which picks make a list. Interceptions with a line are now pulled toward it like the rest of their group. Having prices isn't evidence of an edge.
- **Off switch.** Set the repository variable `PROP_PRICES` to `false`.

## Quarterbacks' rushing yards

Quarterbacks came out 2 to 3 yards too high in 2021 to 2023, 2024 to 2025 and 2026, most for those who rarely run: a pocket passer's few called runs gain about 1 yard, and the
engine gave them about 4.

- **In the engine: missed, not shipped.** A starting value for each quarterback's called runs that depends on how often they are called, fitted on 2021 to 2023 and replayed on the even
  weeks of 2024 to 2026 without a line: CRPS +0.25%, 0.8 standard errors, and worse in 2025.
- **After the simulation: ships** (`sim/calibrate/misses.py`). His yards times a factor that goes from 0.60 at 5 usual yards to 0.90 at 14 and 1 from 25 on.

| Rushing yards, starting quarterbacks | Games | CRPS | Standard errors |
|---|---|---|---|
| 2021 to 2023 (fitted) | 1,470 | -2.3% | 5.0 |
| 2024 to 2026 | 1,376 | -1.9% | 4.2 |
| 2026 | 406 | -2.9% | 3.7 |
| 2026 from Tuesday's news without a line, as our openers are made | 392 | -3.2% | 4.1 |
| 2026 after the correction toward the book's line, as the site shows it | 399 | -0.4% | 1.1 |

So it helps our openers and players without a line. With a line, the site's numbers barely change, because the line already did this work. The three bands behind the factors were chosen
after seeing all years; the straight lines between them were not tried on other shapes.
The fit asked for 1.05 for the most frequent runners, but that made them worse on 2024 to 2026 (1.7%, 3.7 standard errors overall), so they are left alone. That choice was made after seeing those years.

**Longest rush (added 28 December).** It was too high for the same quarterbacks: 9.5 yards against a real 8.6 in 2021 to 2023, and 10.0 against 6.3 in Sunday's nine games of week 16. Its factor goes from 0.65 at 5 usual
rushing yards to 1 from 14 on, fitted on 2021 to 2023 only. Replayed as of Tuesdays without a line, 1,305 starts: CRPS -0.65% in 2024, -1.04% in 2025, -2.25% in 2026, and -1.25% together (2.8 standard errors).
Two similar shapes had been looked at on those years first, so expect a little less. With a book line in 2026 it was slightly worse
after the pull toward the line (287 props, 1.3 standard errors), so it is used only for our openers and for players without a line on their longest rush.

## Tight ends' longest catch

About 1.5 yards too high in every season. Simulated ones are now multiplied by 0.92 (`sim/calibrate/misses.py`), fitted on 2021 to 2023: CRPS -0.7% on 2024 and 2025 (3.1 standard errors),
-1.3% on 2026 as our openers are made (3.4), and -0.3% (1.9) after the correction toward the book's line. Found among 20 stats and positions, so expect a little less.
The same idea for wide receivers' catches passed on past seasons but missed on the 2026 openers (0.2%, 1.2 standard errors), so it is not used.

## Edges of our NFL openers

The corrected chance on the Openers page is the book's fair chance moved 0.25 of the way to ours, in log odds (`openers/trust.json`; range 0.13 to 0.37). It covers the nine stats whose books keep
both sides near even. Marks written first. Fitted on weeks 1 to 9 of 2026 made as on a Tuesday (5,829 props), tested on weeks 10 to 16 (4,343 props):

| Raw edge | We said | Corrected | Won |
|---|---|---|---|
| 6 points or more | 62.3% | 53.2% | 52.6% ± 1.7 |
| 10 or more | 65.8% | 54.2% | 52.9% ± 2.2 |
| 15 or more | 70.3% | 55.5% | 54.7% ± 2.8 |

(± is one standard error.) Brier: ours 0.2560, corrected 0.2496, always half 0.2500. So most of a raw edge is not real, and what is left does not clear a usual price on its own. No past prices exist, so every first
line was taken as a fair 50%. Catches, touchdowns, interceptions, carries and kicking get no corrected chance: their books move the price, and that can't be tested yet.

**A group to follow, fixed on 27 December 2026 before any new game:** those nine stats, our raw chance of the under 65% or more at the first line a book posts after ours, one bet a player and game, the largest
gap. On 2026 it won 58.1% of 881 without the one-bet rule, with about 52.9% needed (2.5 standard errors), but it was found by looking. It is judged on the opening price and the closing price,
from the openers' own files, and not shown on the site as a pick.

## Chance to play after missing a game hurt (27 December 2026)

Until a club's injury report is out, everyone with the same role used to get the same chance to play, about 0.9. That included players who had just been ruled out of a game.
Players who usually play 70% or more of the snaps and were ruled out played the next game 39% of the time in 2020 to 2023 and 45% in 2024 to 2026. Those who played their last game: 95%.

`before_report` in `sim/models/usage.py` now starts from what a player did in his team's last game: played, left early, inactive without an injury, inactive with one, or ruled out. It also counts his role and whether the
coming game is the next one or a later one. The rates come from games finished before the projection. The report takes over as soon as it names a game status, and full practice counts as back.

Replayed as of Tuesday 10 am Eastern without a betting line, weeks 2 to 18 of 2024 and 2025 and 2 to 15 of 2026, 1,000 sims a game. The pass mark was written before the replay, but after the rates above had been counted for all these years. No setting was chosen on them.

| Check | Before | After | Standard errors |
|---|---|---|---|
| Brier score of the chance to play, 2024 | .1283 | .0922 | 17.0 |
| 2025 | .1365 | .1000 | 17.8 |
| 2026 | .1347 | .0982 | 15.7 |
| Miss (CRPS) of all player stats, 720 games | | 0.58% lower | 5.5 |
| Passing yards | | 2.95% lower | 5.5 |
| Players in the same position group as a regular who missed the last game hurt | | 1.49% lower | 1.8 |
| Brier score at the first book line, 2026 | | 0.24% lower | 1.3 |

- Players given 23% played 22 to 24% of the time, and those given 39% played 37 to 40%.
- Most of the gain is quarterbacks: backups get their share when the starter was just out. Receiving stats hardly change.
- Teammates do better when the man stays out (6.1% lower) and worse when he returns (5.5% higher), as they should with a chance near one half.
- Players under 50% get no line of ours on Tuesday and no place on a list of picks. In 2026 that would have been 607 of 13,982 props the books listed.
- Not tested: Wednesday to Friday. The saved history has only each week's final report, so the rule that a limited or missed practice doesn't settle it yet is a judgment. A player who isn't on a published report counts as healthy.
- Not used: ESPN's return date, which has no history here.
- Snap counts come up to a day after a game. At first that made the evening after a game look one week too far back (Bijan Robinson 0.91 on 27 December, hours after he sat out). A game now counts four hours after kickoff, with who missed it read from the inactives and the injury report. On that evening's data he gets 0.42. It also helps Tuesdays, when Monday's snap counts are missing: the 2026 Brier score goes from .0982 to .0963.

## The rest of a live game (28 December 2026)

A live NFL game's page can play the rest of the game in the visitor's browser, from ESPN's live score, clock, ball, timeouts and box score. The quarterback who threw last plays on, and the visitor can change him or take players out.

Replayed on 768 regular season games of 2024 to 2026 (2026 through week 15), with teams and players as known an hour before kickoff, picked up at the end of Q1, halftime, the end of Q3 and with 4:00 left. The marks were written first. 1,000 sims a game.

| Check | Ours | Compared with | Result |
|---|---|---|---|
| Winner, Brier score | .1407 | nflverse's win chance with the spread, .1398 | 0.0009 worse, 95% interval -.0004 to +.0021; the mark was under +.004 |
| Winner, within 3 points in every tenth | 7 of 10 tenths | | **Missed** |
| Final margin, CRPS | 4.28 | simple guess 4.58 | 9.6 standard errors better |
| Final total | 4.60 | 4.98 | 11.9 |
| Passing yards still to come | 13.7 | 17.8 | 14.5 |
| Receiving yards | 4.74 | 5.30 | 76 |
| Rushing yards | 3.60 | 3.93 | 32 |
| Passing yards after a quarterback change, 179 games | 13.7 | starter kept, 42.4 | 11.4 |

The simple guess is the score or stat so far plus the pregame projection times the share of the game left.

- The calibration miss: home teams given 30 to 40% won 26%, 50 to 60% won 47%, and 80 to 90% won 82%. nflverse's chance is off in the same places (34% against 26%, 53% against 47%), each tenth is only 200 to 300 moments, and 30s and 50s lean the same way in 2021 to 2023. Not corrected.
- Today's targets and carries move who gets the ball: catches 1.0%, receiving yards 0.6%, carries 2.2% and rushing yards 1.1% better than the pregame split (7 to 9 standard errors). It does nothing for the winner. Weights fitted on 2022 and 2023.
- 80% ranges held 84% of margins and 85% of totals. With 4:00 left they are wide: 88% and 93%.
- It is as good as a free win chance, not better. Nothing here was compared with live betting lines, so the card says so.
- Not used: how well an offense is playing today beyond the score. ESPN's own win chance was not compared.
- Reading the state from ESPN's plays matched nflverse on 2,011 of 2,038 plays of 14 games; the rest are mostly a yard off after official timeouts.

Run it with `python -m sim.backtest.live --seasons 2024 2025 2026`.

## Playoff stakes (28 December 2026)

What teams do in the last two weeks, by what they still play for. Each season since 2002 was played on 1,200 times with coin flips from the results known before the week. The table's tiebreakers gave all 300 real playoff seeds of 2002 to 2025.

| Before the last week | Teams | Usual quarterback under 60% of his usual snaps | Regular backs and receivers, share of usual snaps | Margin against the season's ratings |
|---|---|---|---|---|
| Seed settled | 67 | 23 of 26 | 50% | -7.5 (error 1.9) |
| In, only small seeds open | 42 | 14 of 26 | 68% | -2.5 (2.7) |
| Bye, home game or a place still open | 286 | 17 of 149 | 91% | +1.4 (0.8) |
| Out | 373 | 22 of 168 | 91% | +0.5 (0.7) |
| Weeks 9 to third-last, all teams | | 243 of 2,551 | 94% | 0 |

Snaps are from 2013 on, for players who played the game before.

- The second-to-last week looks like any other week in every place. Only 7 teams were settled that early.
- Teams that were out, and those that could still get the first pick, played their regulars and did about as well as their season said (first pick in reach: -0.8 points in the second-to-last week, +1.5 in the last). There is no sign of tanking on the field.
- The closing line already has the rest in it: it moves 8.3 points against settled teams. Our openers see no line, so they don't.
- Rule tested: move the margin of a settled team by its 2002 to 2013 miss (6.3 points). On 28 games of 2014 to 2025 the error fell from 13.0 to 10.7 points (z 2.2) and the number came 5 points nearer the closing line. All years had been looked at before the split, so this is not a clean unseen test.
- The same rule a week ahead, times the chance of being settled by then, **missed**: 0.4 points better on 61 games, z 1.0.

The game page shows this as "What's at stake" in the last two weeks. No projection uses it.

Our openers leave out the props of teams in the first two rows, made on the Monday before the last week (`stakes.resting`). Run as of those Mondays in 2023 to 2025, the rule named 17 teams. Of the 15 usual quarterbacks who had played the week before, 13 played under 60% of their usual snaps (not Jared Goff in 2023 or Justin Herbert in 2024). Their regular backs and receivers played 42% of their usual snaps. Game lines are made a week earlier, before this is known, and don't change.

## What-if matchups (28 December 2026)

`sim/whatif.py` gives expected points for any two teams without simulating all 992 pairs. Each team is simulated against 24 others with today's players (384 pairs, 600 sims each, about a minute), and what players add to the ratings is split into one number for each offense and one for each defense.

- On 64 other pairs simulated 2,500 times each, the numbers were 0.36 points off on the margin, 0.32 on the total and 1.2 points on the chance to win (typical miss, simulation noise included). Without today's players the margin was 1.05 off, 4.0 at worst.
- For the 14 games of week 17 that had openers, the spread was within 0.9 points of our opener. Totals were within 1.3 except DEN at NE (2.2 higher), because the what-if leaves out weather.
- It has the same limits as our openers: no betting line in it, and too cautious on big favorites (PHI at SF 11.7 against 17.5 at DraftKings).

## Lead backs in their first game back (30 December 2026)

A usual lead back (10 or more carries a game) got too few runs in his first game back after his team played without him. His last game is often the one he was hurt in, and his backups' newest games are the ones without him. `lead_back` in `sim/models/usage.py` finds these games and multiplies his runs per snap by `BACK_AGAIN` (1.5). Team mates then share out the team's runs as before, so he ends up with about a fifth more. Receivers coming back showed no such miss, and neither did backs after a plain bye week.

Every such game was replayed 2,000 times with and without it, with only what was known before kickoff:

| | Games of these backs | Carries: before, now, real | Rushing yards: before, now, real | CRPS, both together |
|---|---|---|---|---|
| 2017 to 2020 | 95 | 7.9, 9.5, 11.9 | 34, 41, 51 | -11.5% (z -4.5) |
| 2021 to 2026 | 129 | 10.9, 13.0, 12.6 | 46, 55, 56 | -5.4% (z -1.8) |
| All | 224 | 9.6, 11.5, 12.3 | 41, 49, 54 | -8.4% (z -4.3) |

- Their backups got better too (-3.7%, z -2.9). Pass catchers (-0.05%) and the other team (+0.06%) did not change.
- The size was fitted on 2021 to 2026 and judged on 2017 to 2020. The miss had been seen in both before the replay, so 2017 to 2020 is not a fully unseen test of whether it exists.
- 1.25 was replayed as well: -5.7% (z -5.2). It is steadier but leaves more of the miss.
- The replay covers backs who did play. Whether a back plays is a separate chance and is unchanged.

### With players in or out, and your own openers (30 December 2026)

`sim/whatif_players.py` writes `whatif-players.json` (about 245 kB) in the same run: each team's part of any game, its players, and how team mates' snaps, throws and runs change when a regular sits or comes back, worked out by `usage.py` one regular at a time. `whatif-nfl.js` plays it in the visitor's browser with `sim-engine.js`, 3,000 games in 1 to 2 seconds on a desktop. Snaps, shares of the throws and called runs, the spread and the total can be typed in. Nothing is saved, and none of it reaches the openers record.

Checked against the Python engine on 16 pairs of all 32 teams, 2,500 games each:

| | Points, average miss | Change in rushing yards: ours, full, average miss | Change in receiving yards |
|---|---|---|---|
| As expected | 0.2 | | |
| Lead back out | 0.2 | 21.8, 21.6, 0.9 | 2.7, 2.6, 1.0 |
| Top receiver out | 0.2 | 0.8, 1.0, 0.9 | 7.7, 7.6, 0.9 |
| Both out | 0.2 | 21.9, 21.9, 1.4 | 10.6, 10.6, 1.2 |
| Quarterback out | 0.3 | 1.7, 2.1, 1.1 | 2.0, 2.4, 0.9 |

Averages are over players with a real role. Misses of about 1 yard are simulation noise. Passing yards come out about 1% lower in the browser.

- **A missing quarterback moves our spread too little.** In 196 first games without the usual one (2021 to 2026) we took off 1.8 points from the team's rating and the closing line 2.7; for the 55 good teams 1.9 and 3.9. The real margin was 1.7 points worse than ours (error 0.9). Fixed on 31 December 2026, below.
- There is no weather in it, and no betting line unless one is typed in.

## Our own spread, without a betting line (31 December 2026)

Where a game has no line, the engine was held at team ratings made of points alone. It is now aimed at a spread of our own, `sim/models/handicap.py`: how well a team plays from snap to snap (big plays capped), the quarterback
rated apart from his team, the last two months, a backup starting, and who is missing on the offensive line, at receiver and on defense. The total stays what the engine gives. This touches our openers, Build a Line and games
that have no line yet. Games with a line are aimed at the line as before.

What each input is worth was learned from the closing lines of 2021 to 2025 (`python -m sim.backtest.handicap`, to be run again after each season), because a line says what a missing lineman costs with far less noise than a score. No line of the game, or of the season being played, is an input.
Squared error of the spread against real margins:

| Games | Points ratings with players, as replayed before | New | Closing line |
|---|---|---|---|
| 2017 to 2020, weeks 3 to 18 (897) | 179.1 | 172.5 (z -4.0) | 169.8 |
| 2016, weeks 1 and 2, playoffs to 2020, never looked at before (440) | | 149.2 | 147.0 |
| 2021 to 2026, each season with sizes from the others (1,406) | 164.3 | 162.3 (z -1.2) | 156.8 |

- The old column used ratings one week older, which is worth about half a point of it.
- A week ahead, with nobody's absence known, it beats the ratings alone: 180.8 to 177.6 on 2017 to 2020 (z -2.1), 171.6 to 166.6 on 2021 to 2026 (z -3.8).
- The years 2017 to 2020 had been used once before for an earlier version, so they are not fully unseen.
- **It is not an edge.** Where it was 3 or more off the closing line our side covered 55.2% of 281 games to 2020 and 51.1% of 305 since. Break-even is 52.4%.
- The same method for totals failed (190.7 to 194.1), so totals did not change.
- Week 17 of 2026, whose lines were not used: average distance from the books' spread 2.4 points with the ratings alone, 1.8 now.
- The table and the replays used sizes learned with 2026 in. Without it, as shipped, the figures are 172.4 (897 games) and 149.4 (440), and 2026 itself, which those sizes never saw, is 146.6 against 141.5 for the line.
- In Build a Line a backup quarterback who starts now costs what this spread says he does (`backups` in whatif-players.json). All 32 teams at home and away, his team alone changed: the margin falls 2.2 points in the browser, 2.3 asked, typical difference 0.4, largest 1.1. The total falls 1.5.

The full simulator with no line, old aim against new, same seeds, 2024 to 2026 (783 games). The sizes used here were learned with the closing lines of 2021 to 2026, so this checks the rest of the simulator, not the spread itself:

| | Old | New | Closing line |
|---|---|---|---|
| Margin, squared error | 159.2 | 154.9 (z -2.5) | 150.7 |
| Margin, average miss | 9.86 | 9.70 | 9.55 |
| Average distance from the closing spread | 2.19 | 1.91 | |
| Total, squared error | 176.4 | 176.5 (z 0.2) | 168.3 |

The margin was better in each season. Player stats (CRPS, lower is better) moved by less than half a percent, and none got worse by more than chance: passing touchdowns -0.39%, passing yards -0.32% (z -2.2), completions -0.19%, carries -0.09%, rushing yards -0.09%, receptions -0.01%, receiving yards +0.04% (z 0.8).

## Practice reports from Wednesday on (31 December 2026)

Until now a limited or missed practice changed nothing before the club gave a game status, and a player who wasn't on a published report counted as healthy whether or not he had played last week. `sim/models/midweek.py` now turns the first and
second practice report into a chance to play, from the practice pattern, the injury, his last game, his role, his position and a short week. Someone off the report gets the rate of players like him who did or didn't play last week. Game statuses are used as before.

**Who plays.** Fitted on 2020 to 2023, form chosen on 2024, then opened once on 2025 and 2026 to week 16 (458 games). Brier score, present rule with ESPN's midweek "Questionable" against the new one:

| Known | Before | Now |
|---|---|---|
| After the first report | .0919 | .0572 |
| After the second | .0882 | .0511 |

**Player numbers.** Full simulator, no line, as known on Thursday 9 pm Eastern, games of Sunday and Monday, with the 2020 to 2023 numbers. CRPS over all player stats, lower is better:

| Season | Games | Change |
|---|---|---|
| 2024 | 228 | -0.78% (z -1.9) |
| 2025 | 229 | -1.86% (z -4.5) |
| 2026 to week 16 | 197 | -1.66% (z -3.7) |
| All | 654 | -1.40% (z -5.8) |

Quarterbacks -2.3%, backs -0.9%, tight ends -0.9%, receivers -0.5%. Passing yards -3.0%, carries -1.6%, receiving yards -0.4%, no stat worse.

- **One of the marks was missed.** On 2025 and 2026 alone the squared error of our no-line spread rose from 156.4 to 158.5 (z 2.1), over the limit set. So 2024 was run as one more check with three marks written first: spread no worse (170.2 to 168.9, passed), distance from the closing
  spread no worse over all three seasons (7.11 to 6.96, passed), and players better by 2 standard errors on 2024 alone (1.94, just missed). Over the three seasons the spread went from 161.2 to 162.1 (z 1.1) and the total from 173.3 to 174.3 (z 1.1), both within chance.
- Openers are made on Tuesday, before any report, and most games have a betting line by Wednesday that sets the score, so this mostly moves players.
- A practice report counts from the moment our own copy of it was saved. nflverse's file is usually read the next morning.
- The same evening, the report on NFL.com's injuries page is used too (`club_reports` in sim/ingest/build.py, from data/news/nfl-report.json). All 330 players of 31 December matched to ours by name and team. The page often leaves the injury empty midweek;
  then ESPN's or nflverse's counts, and without any the chance stays as it was (50 of the 62 limited or missing skill players had one). A second report equal to the first shows only the next morning, through nflverse.
- `sim/snapshot.py` used to save a status only when it changed, so a player who missed two practices in a row looked as if he had left the report. Now a club's whole report is saved once for each day it reports, changed or not. The replays
  above had every day's report, so live runs match them only from the first full week after this went in. News from ESPN about one player no longer counts as a new practice report of his club.
- **After the final reports.** Someone off the report also gets his rate from last week then, until the inactive lists. Checked on 27 weeks of 2024 to 2026 as of Saturday 9 pm Eastern, Sunday games: Brier over all 11,123 players .0747 to .0460,
  better in each season. Half of them moved by more than 2 points, mostly healthy scratches such as third quarterbacks.
- **The next quarterback up** is the exception (`Usage.starting`): the passer the books list, or the first on the club's chart who is not ruled out, gets a starter's chance even if he was the third man last week. Without it Jameis Winston, who started
  for the Giants in week 11 of 2025, stood at 29%. All 81 quarterbacks this moves by more than 2 points in those 27 weeks were active.
- **Player numbers on Saturday evening**, with the betting line, 296 games: all stats -0.09% (z -0.5), so no proven gain overall. Backs -0.49% (z -3.4), tight ends -0.59% (z -3.4), carries -0.85% (z -4.2). By season +1.39% (z 2.0), -0.53% (z -1.9) and -1.29% (z -3.4).
  2024 is worse because its charts, from an older weekly source, had the wrong starter in 26 of 198 team games; since 2025 the daily charts had 17 of 394 wrong. Where the right man was first, passing yards got better in all three seasons. Margin and total unchanged.
- Known limit: when the chart is wrong and the books list no passer yet, we are now surer of the wrong man than before.
- The numbers that ship were fitted again on 2020 to 2026. The daily reports they come from are public pages of the clubs, collected at github.com/dllaird/NFL-Will-He-Play (no licence given) and github.com/russellkt/practice-report-archive. Only fitted numbers are kept here, no rows.
- Scripts and pass marks: the project's files, news/early/nfl and nfl-check/midweek.

## Priced props are pulled toward the fair chance in the price (31 December 2026)

For catches, passing touchdowns and interceptions the book mostly moves the price, not the line. Until now they were pulled toward an even chance at the line, whatever it cost. When both DraftKings prices of the shown line are known they are now pulled toward the fair chance in them, as the NBA side does: log odds = fair + 0.1951 x (ours - fair). Without two prices, and for every other stat, nothing changes.

The size was fitted on weeks 1 to 8 of 2026 and tested once on weeks 9 to 16 by the thread that studied past odds (1,903 props, Brier .2456 to .2424, z -2.3 by game). A second replay with its own sums, at DraftKings' closing price:

| Weeks 9 to 16 | Props | Before | After | z |
|---|---|---|---|---|
| All three | 1,885 | .2456 | .2417 | -3.0 |
| Catches | 1,480 | .2457 | .2419 | -2.6 |
| Passing touchdowns | 202 | .2371 | .2307 | -1.5 |
| Interceptions | 203 | .2536 | .2517 | -0.6 |

- **One size was left out after the test.** The tested form also had a constant of +0.0738 toward the over. The second replay, with more of weeks 1 to 8 in it, fitted -0.007 there, and overs came in less often than their price said in both halves (47.5% against 48.8%, 47.2% against 49.1%). With the constant the test reads .2425 (z -2.3), so it passes either way. The table is not a fresh test of the form without it.
- **This is no edge.** The price alone scores .2420, level with ours (z -0.6). The gain is from reading the price.
- **An early price helps less.** With the first price seen for the same line: .2454 to .2434 (z -1.5, 1,597 props). Live prices come from one look up to 36 hours before kickoff and one in the last 45 minutes, so most of the gain is in the last run before a game.
- On weeks 1 to 8 the change was -.0015 (z -1.2).
- The weekly refit leaves this size alone, because finished props are kept without prices. Refit it by hand once 2027 has prices.
- Scripts and the full list of what missed: the project's files, nfl-check/propline.

## Starting quarterbacks of past games are read from the plays (31 December 2026)

The games file's starting quarterback is wrong in some weeks of recent seasons: it keeps a man who started earlier. Seattle's weeks 3 to 6 of 2026 named Drew Lock while Sam Darnold took every snap. It was found by laying the 2026 replay beside the books' closing lines, where six games carried 88% of the books' lead on pass attempts.

| Season | Team games | Named man is not the first passer | Named man never took a snap, another threw 20+ |
|---|---|---|---|
| 2020, 2021, 2023 | 1,678 | 2 | 0 |
| 2022 | 568 | 7 | 4 |
| 2024 | 570 | 37 | 28 |
| 2025 | 570 | 8 | 6 |
| 2026, weeks 1 to 16 | 480 | 17 | 12 |

For a game with play-by-play, `real_starters` in `sim/ingest/build.py` now takes the quarterback of the team's first pass play or sack (a rostered quarterback, so a receiver's trick pass does not count). Games without plays keep the file's name. Coming games are not touched: their starter comes from ESPN in `sim/ingest/live.py`.

The same replay before and after, same seed, 1,000 runs a game (CRPS, z by game):

| Stat | 2024 and 2025 (544 games) | z | 2026 (240 games) | z |
|---|---|---|---|---|
| Pass attempts | -19.8% | -5.1 | -12.1% | -2.7 |
| Completions | -17.7% | -5.0 | -10.8% | -2.7 |
| Passing yards | -15.7% | -5.1 | -9.9% | -2.7 |
| Passing touchdowns | -5.2% | -4.4 | -2.0% | -1.5 |
| Interceptions | -3.3% | -3.6 | -2.8% | -2.2 |
| Carries | -2.0% | -4.0 | -0.2% | -0.9 |
| Rushing yards | -1.5% | -4.3 | 0.0% | -0.2 |
| Catches | 0.0% | -0.8 | -0.2% | -2.5 |
| Receiving yards | -0.1% | -1.9 | -0.2% | -2.4 |

- **This is a cleaner replay, not a better forecast of coming games.** The site never showed these games; it went live in week 16 with ESPN's starters.
- **It does reach live numbers through history.** Who started past games feeds the quarterback part of our own spread (`sim/models/handicap.py`), the usage fit, team profiles and the scoring features. Seattle and Miami are the teams most affected this season.
- **Sizes fitted on 2024 to 2026 replays were fitted with this noise in them**: the pull toward the line (`trust.json`), the own-spread sizes, the quarterback corrections. Refit each only with its own test.
- With the fix the books' lead over our raw 2026 passing projections is 2 to 4% of squared miss, not 13 to 18%.
- Scripts and the wider study this came from: the project's files, model-misses.

## Ready for the playoffs (31 December 2026)

A check of everything a playoff game passes through, before the first one on 16 January 2027. The 65 playoff games of 2021 to 2025 were replayed with today's code (1,000 runs a game); the engine, the week tabs, grading and the run plan already handle weeks 19 to 22. Four faults were found.

**1. A playoff game could not be simulated until five days before its kickoff.** The store dated every playoff game as known from five days before kickoff, so `project` found no such game earlier. Last season's Monday night wild card game would have failed every run from Sunday night to Wednesday evening, and the watcher would have reported each as late. A round's games are now known four hours after the last kickoff of the round before (`games_tables` in `sim/ingest/build.py`).

**2. Nothing could be simulated before nflverse listed the game.** nflverse adds each round some time after it is set. `with_site_playoffs` now adds a coming wild card, divisional or conference game from the site's own schedule (ESPN) when nflverse lacks it, under the id nflverse will use, and fills in ESPN's id where nflverse left it empty. Rebuilt from ESPN alone, last season's six wild card games match nflverse's rows in every column the simulator reads, apart from two kickoffs nflverse has as 8:00 pm and ESPN as 8:15. Such a game has no betting line until nflverse has one, so it is aimed at our own spread until then.

**3. The Super Bowl could be missed.** ESPN gave the Pro Bowl a playoff week of its own in 2025, which made the Super Bowl its week 5; the schedule update only asked for week 4. In 2026 it is week 4 again. The update now asks for both and keeps the game with two real teams. `nflWeekQuery` in `template.html`, which refreshes live scores, still asks for week 4 only.

**4. Both teams of every divisional game got the points for a week off.** Our own spread counts 0.97 points for a team coming off a bye, found by the gap to its last game. Playoff games were left out of that count, so a wild card winner looked as rested as the top seed. Checked on 2025: only Denver and Seattle get it now. This reaches openers, Build a Line and games without a betting line.

### Rested starters (on, Dean said yes on 31 December 2026)

A team with nothing left to win sits its regulars in the last week. The playing-time table read that as a normal game: starters lost their place, stand-ins won it. In the first playoff game of the 21 teams this happened to in 2021 to 2025, regular backs, receivers and tight ends played 45.3 snaps against our 38.7, and the others with a role 17.4 against 22.9.

The rule, fixed before any result was seen (`rest_games` in `sim/models/usage.py`): a team's last regular-season game is a rest game when at least half of its regulars (usual share 50% or more, three or more of them) played under 40% of their usual share. That game is left out of the history of the team's players, as if it had been a bye. Nothing was tuned. A first wording that looked at the quarterback alone was dropped before testing because it caught plain quarterback changes.

Change in CRPS, same seed, z by team and game:

| Stat | Rested teams' first game, 2024-25 (9 teams) | z | 2021-23 (12 teams) | z | All other playoff games (109) | z |
|---|---|---|---|---|---|---|
| Snaps | -34.0% | -4.8 | -28.4% | -2.8 | -1.1% | -3.6 |
| Targets | -14.6% | -3.2 | -12.0% | -2.3 | -0.1% | -0.5 |
| Catches | -12.5% | -3.3 | -10.7% | -2.4 | -0.1% | -0.3 |
| Receiving yards | -5.6% | -1.8 | -9.2% | -2.4 | 0.0% | 0.1 |
| Carries | -24.1% | -2.5 | -2.8% | -0.5 | -0.9% | -1.6 |
| Rushing yards | -15.0% | -2.1 | -2.5% | -0.6 | -0.8% | -1.9 |

With the rule the regulars are at about 44 snaps. The pass marks were: snaps at least 3% better with z of -2 or lower on 2024-25, the four counting stats together not worse, and no stat more than 0.5% worse elsewhere. All three held.

A side check then showed the rule making week 1 of the next season slightly worse when the game stayed out for good (snaps +1.2%, z 3.3, weeks 1 of 2022 to 2025): by September a rest game is useful history. So it only leaves out rest games of the season being played, which the playoffs follow at once. The table is from the replay with that narrower rule; week 1 of 2025 is identical with and without it, and weeks 2 and 3 never changed.

- The last week is read from the schedule, not taken as the newest week played. A first version did the latter, and in the middle of a season it would have left out about 50 team games of 2021 to 2026 in which injuries took the regulars (found by the NFL simulator thread before the rule was on). The table is from the corrected rule on the code of 1 January 2027; weeks 16 to 18 of 2025 are identical with it on and off.
- The switch is `REST_GAMES` in `sim/models/usage.py`. Set it to False to undo.
- **Still open:** regulars of every playoff team play a little more than we say (45.2 snaps against 43.5 on teams that did not rest). Not tested.
- The replay used a store built before the starting quarterback fix above; both sides of each comparison used the same one.
- Plan, scripts and replays: the project's files, playoff-ready.

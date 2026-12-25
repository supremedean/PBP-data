# NFL simulator reports

## Phase 0: repo summary, data audit and plan

Checked 2026-12-25 (UTC), with 224 of 272 regular-season games finished. No simulator code exists yet, and no existing file was changed.

**Status:** waiting for Dean's review. nflverse, ESPN and Open-Meteo's forecast and Historical Forecast APIs were tested directly. The Previous Runs API was only checked in its documentation.

### 1. What changes the plan

| # | Finding | Effect |
|---|---|---|
| 1 | ESPN's feed carries no NFL prop prices. None of the 154,845 entries across all 224 finished games has one. NBA entries do. This is the feed, not a bug in our parser. | No-vig price, fair odds against the book, and Brier against the closing price cannot be computed for NFL today. |
| 2 | ESPN still serves opening and last lines for all 224 finished games of 2026, but returned nothing for the 20 games tried from 2022 to 2025. We have saved only 70 games. | The test against DraftKings lines can cover all of 2026 (about 9,600 props) for free, but no earlier season. |
| 3 | nflverse injury files have one row per player per week, holding the final status. The modified time exists for 2020 to 2024 and is gone from 2025. | Day-by-day practice history cannot be rebuilt for past seasons, and 2025 on needs a conservative publication-time rule. |
| 4 | Open-Meteo's Historical Forecast API stitches together the first few hours of each model run. | It is close to observed weather, so using it as a pre-game forecast would leak. Fixed-lead forecasts mostly start in January 2024. |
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

#### Weather, Open-Meteo (Forecast and Historical Forecast tested; the rest from documentation)

| API | What it returns | Starts | Use |
|---|---|---|---|
| Forecast | Current forecast, including gusts and snowfall | Now | Upcoming games |
| Previous Runs | Value predicted 1 to 7 days earlier. Gusts are not listed. | January 2024 for most models; GFS temperature March 2021 | Backtests from 2024 |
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

1. **Player prop prices.** No free source checked has NFL prop prices. Recommended: stay free through Phase 5, grade against the lines, and show fair odds without a book price beside them. The alternative is The Odds API (paid), which adds prices and history back to May 2023.
2. **The 11 wrong timestamps** in SF at LAR. Recommended: fix them in a separate change, using the nflverse times.
3. **Playoffs.** Recommended: extend the schedule fetch to the postseason. This changes an existing script and what the NFL tab shows.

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

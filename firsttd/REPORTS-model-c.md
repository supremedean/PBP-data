# Model C's own report (kept for history)

This describes the model that the merged one was built from. Where it differs from [REPORTS.md](REPORTS.md), that file is right: the drive model no longer decides who scores first, and the first quarter correction and the 78% defer rate are gone.

Checked 2026-12-25 (UTC), with 224 of 272 regular-season games of 2026 labelled. Tables marked with a `num` comment in the source come from the backtest and need refreshing when the model is refitted.

**Status:** built and tested on past games. No projection has been graded on a live game yet, and the scheduled job has not yet run on GitHub.

## Summary

**What it does.** For every upcoming NFL game it gives each player's chance of scoring the game's first touchdown, his team's first touchdown, and any touchdown. It also gives each defense and special teams unit, the chance of no touchdown, and details such as the chance of a touchdown on the opening drive. In every game the first touchdown chances add up to 100%.

**Does it work?** On 1,424 games from 2021 to 2025, replayed in order, it is clearly better than a simple method at naming the scorer. It held up on 224 games of 2026, with a smaller and less certain lead.

<!-- num -->
| Measure | Seasons | Model | Simple method | Difference | 95% range |
|---|---|---|---|---|---|
| First scorer, log loss (lower is better) | 2021 to 2025 | 2.932 | 3.012 | -0.080 | -0.101 to -0.057 |
| First scorer, log loss | 2026 | 2.882 | 2.945 | -0.063 | -0.111 to -0.015 |
| Team to score first, log loss | 2021 to 2025 | 0.8703 | 0.8706 | -0.0003 | -0.0047 to +0.0043 |
| First scorer among the top 3 names | 2021 to 2025 | 35.2% | 33.1% | +2.0 points | +0.3 to +3.9 |

- **The gain comes from the players.** Better estimates of who gets the ball near the goal line do almost all of the work.
- **The team part is a tie with the betting line.** The spread and total already say nearly all we can about which team scores first.
- **The chances are close to what happened.** In groups of 300 or more, the largest gap for first touchdowns in 2021 to 2025 is 1.95 points. That misses the 1.5 point target: players we gave over 15% scored first 19.4% of the time, against a predicted 17.5%.

**What it cannot show yet.** It has never been compared with sportsbook touchdown prices, because no free source has them. So nothing here says it can beat a book. A better score than our own simple method is a much lower bar.

**What Dean must decide.** Whether to pay for The Odds API, at $30 a month. That is the only way found to test against real prices from past seasons. See [Decisions](#decisions-for-dean).

## How the repo works

The site's update flow, page structure and current props model are described in [sim/REPORTS.md](../sim/REPORTS.md). This model adds:

| Path | What it holds |
|---|---|
| `firsttd/` | The model, its tests and this report. [SCHEMA.md](SCHEMA.md) describes how the parts fit together. |
| `sim/features/scoring.py` | Player usage and touchdown shares, placed there so the simulator can use them too |
| `data/firsttd/` | Checked labels since 2016, one projection file per game, and the track record |
| `firsttd-page.js`, `firsttd-page.css` | The First TD tab |
| `.github/workflows/firsttd.yml` | The scheduled job. It commits only `data/firsttd`. |

**How far the simulator is.** Its Phases 0 to 2 are done. It plays full games between two league-average teams. It has no real teams or players yet, which are its Phases 3 and 4. So the first touchdown model uses its own drive model today, and the simulator serves as a check. The code that lets the simulator take over is written and stays off until its team and player models pass their backtest.

## Source audit

All checks were made on 2026-12-25.

### Football data

| Data | Seasons | Measured | Gaps |
|---|---|---|---|
| nflverse play-by-play | 2016 to 2026 | 2,985 of 2,986 finished games | The last game was waiting for its nightly file |
| Closing spread and total | 2016 to 2026 | All 2,986 finished games | No time stamp, so treated as known at kickoff |
| Snap counts | 2016 to 2026 | 274,024 rows; 1 has no matching player ID, and he took no offensive snap | None that matter |
| Snap rows for scorers | 2016 to 2026 | 14,479 of 14,479 rushing and passing touchdowns have a snap row for the scorer | None |
| ESPN scoring plays | 2016 to 2026 | All 2,986 finished games | The clock is the time of the score. nflverse gives the time of the snap. |
| ESPN game IDs in nflverse | 2016 to 2026 | 3,033 of 3,033 games, upcoming ones included | None |
| Injury reports | 2016 to 2026 | 5,104 to 6,215 rows a season (5,171 so far in 2026) | No filing time from 2025, so a report counts as public from 8 pm Eastern |
| Game-day inactives | 2019 to 2026 | 2,798 to 3,611 rows a season | None before 2019. The model uses them from 2020 and uses who took a snap before that. |
| Coin toss winner | none | Not found in any free data | See the team model |

nflverse numbers plays in a way that is sometimes out of order: about 1,600 to 2,050 rows a season since 2022. The labels use its separate order column instead.

### Prices

| Source | What we found | Used |
|---|---|---|
| ESPN, DraftKings markets | First and anytime scorer markets are listed for 16 upcoming games, 810 entries in total. None has a price. | No. The code reads a price if one ever appears. |
| Kalshi | It has first touchdown markets. Its developer agreement (section 3.1) forbids storing or sharing its data except for your own trading. | No |
| The Odds API | Paid. Player prices go back to 3 May 2023. | Built but switched off, and never called |
| A price typed on the page | Dean types the price he sees and the page shows the break-even chance and the gap | Yes. It is not saved to the repo. |

**What The Odds API would cost.** The $30 plan has 20,000 credits a month. A past snapshot costs 10 credits per market, per region, per game. One closing snapshot of first and anytime touchdown is 20 credits a game.

| Games | Number | Credits, both markets | Credits, first touchdown only |
|---|---|---|---|
| One full season with playoffs | 285 | 5,700 | 2,850 |
| 2023 to 2025 | 855 | 17,100 | 8,550 |
| 2026 so far | 224 | 4,480 | 2,240 |
| All of the above | 1,079 | 21,580 | 10,790 |

So both markets for every available season need just over one month of the plan, and the first touchdown market alone fits in one month. These figures use one US region and exclude any charge for looking up game IDs. The cost of collecting live prices was not checked.

### How sportsbooks settle these bets

"Yes" or "no" means the book's own rules say so. The copies we could read are old, and long documents were read through a tool that shortens them. Check the book's app before relying on this. The full table is in `rules.json`.

| Question | DraftKings (Jun 2023) | FanDuel (Dec 2023) | Fanatics (Oct 2024) |
|---|---|---|---|
| Overtime counts | Yes | Yes | Yes |
| Defense can be bet and counts | Yes | Yes | Yes |
| Returns count for the defense bet | Unclear. A bet named "Defense" excludes them. | No | Yes |
| Return touchdown counts for the returner | Not found | Not found | Yes |
| Refund if the player takes no snap | Yes | Yes | Yes. A special teams snap counts as playing. |
| "No touchdown" can be bet | Not found | Yes | Wins if offered. If it is not offered, bets are refunded. Not confirmed. |
| Player enters after the first touchdown | Not found | Not found | Not found |

- **Caesars:** only an undated copy could be read, so nothing is confirmed. It suggests that a player who is suited up has action on a first touchdown bet.
- **BetMGM:** the football section could not be read.
- **Late entry:** no sportsbook document we read covers it. We treat it as a loss, which is the cautious choice.

## Phase 1: who scored first

2,986 games finished from 2016 to 2026, and 2,985 have a label. Houston at Philadelphia in week 16 was waiting for its play-by-play file.

| Season | Labelled games | Pass | Rush | Defense | Special teams | No touchdown |
|---|---|---|---|---|---|---|
| 2016 | 267 | 146 | 106 | 8 | 5 | 2 |
| 2017 | 267 | 156 | 95 | 9 | 5 | 2 |
| 2018 | 267 | 151 | 97 | 13 | 4 | 2 |
| 2019 | 267 | 155 | 91 | 12 | 8 | 1 |
| 2020 | 269 | 154 | 103 | 10 | 2 | 0 |
| 2021 | 285 | 165 | 105 | 11 | 2 | 2 |
| 2022 | 284 | 162 | 100 | 13 | 7 | 2 |
| 2023 | 285 | 159 | 111 | 8 | 4 | 3 |
| 2024 | 285 | 152 | 118 | 9 | 4 | 2 |
| 2025 | 285 | 167 | 102 | 10 | 5 | 1 |
| 2026 | 224 | 128 | 90 | 3 | 2 | 1 |
| **All** | **2,985** | **1,695** | **1,118** | **106** | **48** | **18** |

**Agreement.** nflverse and ESPN name the same team, quarter and scorer in all 2,985 games. In 2026 the site's own play log (`logs/nfl.json`) also agrees in all 224.

**The one difference.** Atlanta at Detroit, 2017 week 3. ESPN has the clock at 8:17 and nflverse at 8:46 for the same Mohamed Sanu catch, which was ruled a touchdown after a challenge. It was settled by hand in favor of nflverse. The scorer is not in doubt.

**Timing.** For 223 first touchdowns of 2026, the time stamp was compared with the site's play log. 218 agree within 2 seconds, 4 differ by over 5 seconds, and the largest gap is 42 seconds.

**Overtime.** One game had its first touchdown in overtime: San Francisco at Arizona in 2017, a pass to Larry Fitzgerald.

**A caution.** ESPN and nflverse both start from the league's own data feed. Agreement shows that nothing was lost or misread along the way. It is not two independent witnesses.

## Phase 2: which team scores first, and how

**In plain words.** The model works out how each drive is likely to end: rushing touchdown, passing touchdown, touchdown for the other team, field goal, punt, turnover, or end of the half. This depends on field position, time left, both teams' expected points from the spread and total, whether it is the team's first drive, and who is at home. It then follows the game drive by drive from the kickoff and adds up every path to a first touchdown. This is exact arithmetic, not random simulation.

- **Opening kickoff.** Toss winners are not in free data. A newspaper count for 2025 through week 15 has 45 of 208 toss winners choosing to receive, so 78% deferred. Each coach starts at that rate and moves with how often his team received.
- **Kickoff rules.** Only the latest 900 kickoffs are used, because the rules changed in 2024 and 2025.
- **Good and bad days.** Teams have good and bad scoring days, so the model averages over three versions of each game.
- **Blend.** The final number is 75% drive model and 25% a plain formula on the closing line. The plain formula alone is the simple method in the team tables.

Log loss for the seven ways a game's first touchdown can come (either team's rush, pass, or defense and returns, or none):

<!-- num -->
| Seasons | Games | Simple | Drive model | Blend, shipped | Blend against simple, 95% range |
|---|---|---|---|---|---|
| 2018 to 2020, used for tuning | 803 | 1.5605 | 1.5486 | 1.5495 | -0.0110 (-0.0185 to -0.0036) |
| 2021 to 2025 | 1,424 | 1.5401 | 1.5397 | 1.5385 | -0.0016 (-0.0061 to +0.0032) |
| 2026 | 224 | 1.4650 | 1.4619 | 1.4617 | -0.0033 (-0.0132 to +0.0066) |

After the tuning seasons the lead is too small to tell from luck.

Predicted against actual, 1,648 games from 2021 to 2026:

<!-- num -->
| Event | Predicted | Actual |
|---|---|---|
| Home offense scores first | 50.3% | 52.4% |
| Away offense scores first | 44.0% | 42.2% |
| First touchdown is a rush | 37.9% | 38.0% |
| Defense or return | 5.2% | 4.7% |
| No touchdown | 0.4% | 0.7% |
| Touchdown on the opening drive | 24.2% | 23.7% |
| First touchdown in the first quarter, before the fix below | 71.9% | 68.4% |
| Home team receives the opening kickoff | 49.9% | 51.3% |

- The first quarter number was too high, so the published one is multiplied by 0.967. This changes only that number.
- The coach estimates are weak. Split in thirds, the home team was given a 41%, 50% and 59% chance to receive, and received 46%, 54% and 54% of the time.

## Phase 3: which player

**In plain words.** Given a team's rushing or passing touchdown, who scores it? Each past carry and target is worth the chance of a touchdown from that spot on the field. The model estimates each player's snaps and his touchdown value per snap, then splits the team's touchdowns.

- **Recent games count more.** The weight halves every 1.5 games for snaps and every 12 games for value per snap. A game he left early counts a quarter.
- **Small samples are pulled in.** A new player starts from the average for his position and place on the depth chart.
- **Injuries.** Out is about 0%. Doubtful plays about 2% of the time. Questionable plays 68% overall, 43% if he did not practice, and 84% after a full practice. Teammates at his position get 80% of a missing player's snaps.
- **Everyone else.** Each team has an "other players" row for anyone not listed.

Log loss for the scorer, given the right team and the right type of touchdown:

<!-- num -->
| Touchdowns | Seasons | Number | Model | Season touchdown share | Recent usage share | Against the better one, 95% range |
|---|---|---|---|---|---|---|
| Game's first, rush | 2021 to 2025 | 536 | 1.309 | 1.463 | 1.468 | -0.154 (-0.209 to -0.100) |
| Game's first, pass | 2021 to 2025 | 805 | 2.043 | 2.238 | 2.270 | -0.195 (-0.241 to -0.152) |
| Game's first, rush | 2026 | 90 | 1.259 | 1.325 | 1.496 | -0.067 (-0.171 to +0.053) |
| Game's first, pass | 2026 | 128 | 2.097 | 2.241 | 2.224 | -0.127 (-0.239 to -0.028) |
| All, rush | 2021 to 2025 | 2,616 | 1.362 | 1.528 | 1.549 | -0.166 (-0.193 to -0.138) |
| All, pass | 2021 to 2025 | 4,184 | 2.057 | 2.225 | 2.236 | -0.169 (-0.188 to -0.148) |
| All, rush | 2026 | 434 | 1.264 | 1.428 | 1.413 | -0.148 (-0.237 to -0.069) |
| All, pass | 2026 | 675 | 2.073 | 2.263 | 2.248 | -0.175 (-0.240 to -0.111) |

The 90 first rushing touchdowns of 2026 are too few to separate skill from luck. The larger set of all touchdowns shows the same lead clearly.

## Phase 4: joining the parts, and prices

- **Game's first touchdown** is the team chance times the player's share.
- **Team's first** uses each team's own first touchdown, including games where the other team scored first.
- **Anytime** treats a team's touchdown count as the result of nine scoring chances (a binomial count). Real counts vary less than the usual Poisson count allows.
- **Checks that stop the run.** Each game must add up to 100%, and a player's chances must rise from game's first to team's first to anytime.
- **Prices.** The code removes the book's cut in three ways and turns our chances into fair odds. It has only been tested on made-up prices.

**Against the simulator.** Two average teams with 22.8 expected points each, next to real games from 2024 to 2026:

| First touchdown | Real, 794 games | Simulator, 40,000 games | Drive model |
|---|---|---|---|
| Rushing | 39.0% ± 3.4% | 40.6% | 38.4% |
| Receiving | 56.3% ± 3.5% | 55.3% | 57.1% |
| Defense or return | 4.2% ± 1.4% | 4.0% | 4.2% |
| None in the game | 0.5% ± 0.5% | 0.2% | 0.3% |
| In the first quarter | 68.5% ± 3.2% | 71.9% | 70.5% |
| Touchdown on the opening drive | 24.3% ± 3.0% | 26.1% | 26.2% |

The two models agree within the limits set for them (2 points per team). The simulator is slightly high on first quarter touchdowns.

## Phase 5: the page

The First TD tab has a ranked board, a page for each game and player, team histories, and the track record. It works on phones and desktop, in light and dark, and passes 164 browser checks on made-up data. Because there are no prices, the board ranks by our chance and shows the fair price. Existing tabs were not changed. The new tab adds a header button and a phone button.

The page warns when numbers are old, when a player is not certain to play, and when the inactive lists were not yet known. It calls nothing a sure thing.

## Phase 6: updates and grading

| Run | When |
|---|---|
| All upcoming games | Daily at 13:41 UTC (8:41 am Eastern in winter) |
| After injury reports | 01:11 UTC on Thursday, Friday and Saturday, which is the evening before in the US |
| Games about to start | Twice an hour in season. It stops in seconds unless a game starts within 1 hour 45 minutes. |

- GitHub often starts scheduled jobs late, so a run at an exact time before kickoff cannot be promised.
- The job has its own queue, so it cannot cancel the site's main update.
- A full export of 16 games took 16 seconds here, and rebuilding the data store takes about 15 seconds once files are downloaded. The job's limit is 20 minutes.
- The 16 game files are 53 to 61 KB each, under the 100 KB limit.
- Projections are graded after each game against the checked labels. 0 are graded so far.

## Backtest

**How it was run.** Weeks were replayed in order. The team model was refitted before each week on earlier games only. Player settings were fitted on 2017 to 2020. The results below are for 2021 to 2025, with 2026 kept apart. Every range compares the two methods on the same games.

**The simple method.** The closing line gives the team chances. A player's share is the average of his share of the team's touchdowns this season and his share of its last five games' carries or targets. On 2018 to 2020 that average did better than either half alone, so it is the harder bar.

### Main results

<!-- num -->
| Measure | 2021 to 2025: model | Simple | Difference, 95% range | 2026: model | Simple | Difference, 95% range |
|---|---|---|---|---|---|---|
| First scorer, log loss | 2.9324 | 3.0124 | -0.0800 (-0.1012 to -0.0570) | 2.8817 | 2.9451 | -0.0634 (-0.1109 to -0.0145) |
| First scorer, Brier for the whole game | 0.9277 | 0.9315 | -0.0037 (-0.0056 to -0.0018) | 0.9183 | 0.9206 | -0.0024 (-0.0068 to +0.0018) |
| Team first, log loss | 0.8703 | 0.8706 | -0.0003 (-0.0047 to +0.0043) | 0.7869 | 0.7921 | -0.0052 (-0.0142 to +0.0043) |
| Team first, Brier | 0.5316 | 0.5319 | -0.0003 (-0.0035 to +0.0029) | 0.4959 | 0.4978 | -0.0018 (-0.0084 to +0.0045) |
| Team's first scorer, Brier per player | 0.0599 | 0.0602 | -0.0004 (-0.0005 to -0.0002) | 0.0603 | 0.0606 | -0.0003 (-0.0007 to +0.0002) |
| Anytime, Brier per player | 0.1127 | 0.1146 | -0.0019 (-0.0023 to -0.0014) | 0.1128 | 0.1145 | -0.0017 (-0.0028 to -0.0006) |
| First scorer in the top 3 names | 35.2% | 33.1% | +2.0 points (+0.3 to +3.9) | 39.3% | 36.2% | +3.1 points (-0.9 to +7.1) |

Log loss punishes giving a low chance to what happened. Brier is the squared miss. Lower is better for both. "Team first" here has four outcomes: home offense, away offense, defense or return, and none.

### Where the gain comes from

<!-- num -->
| Version | First scorer log loss, 2021 to 2025 | Model's lead, 95% range | 2026 | Model's lead, 95% range |
|---|---|---|---|---|
| Line with season touchdown shares | 3.0737 | -0.1413 (-0.1690 to -0.1119) | 2.9994 | -0.1177 (-0.1778 to -0.0585) |
| Line with recent usage shares | 3.1039 | -0.1715 (-0.2100 to -0.1299) | 3.0398 | -0.1580 (-0.2547 to -0.0667) |
| Line with the average of both (the simple method) | 3.0124 | -0.0800 (-0.1012 to -0.0570) | 2.9451 | -0.0633 (-0.1108 to -0.0145) |
| Our team model with simple shares | 3.0118 | -0.0794 (-0.1006 to -0.0575) | 2.9410 | -0.0592 (-0.1051 to -0.0117) |
| Line with our player shares | 2.9332 | -0.0008 (-0.0053 to +0.0040) | 2.8866 | -0.0048 (-0.0145 to +0.0047) |

The last row is the point: the closing line with our player shares does as well as the full model. The drive model earns its place by giving timing, opening drives and each team's own first touchdown.

### By season

<!-- num -->
| Season | Games | First scorer: model | Simple | Team first: model | Simple |
|---|---|---|---|---|---|
| 2018 (tuning) | 267 | 2.9250 | 3.0246 | 0.9041 | 0.9156 |
| 2019 (tuning) | 267 | 2.9622 | 3.0487 | 0.9184 | 0.9262 |
| 2020 (tuning) | 269 | 2.9246 | 3.0319 | 0.8221 | 0.8223 |
| 2021 | 285 | 2.9773 | 3.0344 | 0.8643 | 0.8602 |
| 2022 | 284 | 3.0895 | 3.1831 | 0.9128 | 0.9132 |
| 2023 | 285 | 2.8344 | 2.9319 | 0.8457 | 0.8469 |
| 2024 | 285 | 2.8523 | 2.9328 | 0.8734 | 0.8729 |
| 2025 | 285 | 2.9090 | 2.9803 | 0.8556 | 0.8598 |
| 2026 | 224 | 2.8817 | 2.9451 | 0.7869 | 0.7921 |

The scorer model leads in all nine seasons. The team model leads in seven, usually by very little.

### Do the chances hold up?

Game's first touchdown:

<!-- num -->
| Our chance | 2021 to 2025: player-games | Predicted | Happened | 2026: player-games | Predicted | Happened |
|---|---|---|---|---|---|---|
| Under 3% | 21,115 | 1.3% | 1.2% | 3,411 | 1.3% | 1.1% |
| 3% to 6% | 8,488 | 4.3% | 4.0% | 1,371 | 4.4% | 4.6% |
| 6% to 10% | 5,032 | 7.6% | 8.4% | 752 | 7.5% | 8.2% |
| 10% to 15% | 1,822 | 11.9% | 12.0% | 257 | 12.2% | 12.1% |
| Over 15% | 510 | 17.5% | 19.4% | 105 | 18.0% | 24.8% |

Any touchdown:

<!-- num -->
| Our chance | 2021 to 2025: player-games | Predicted | Happened | 2026: player-games | Predicted | Happened |
|---|---|---|---|---|---|---|
| Under 3% | 4,957 | 1.9% | 2.2% | 798 | 2.0% | 2.1% |
| 3% to 6% | 5,983 | 4.4% | 4.2% | 1,009 | 4.4% | 3.5% |
| 6% to 10% | 5,584 | 7.9% | 7.0% | 828 | 7.8% | 8.3% |
| 10% to 15% | 5,140 | 12.4% | 11.9% | 838 | 12.3% | 12.0% |
| 15% to 25% | 7,051 | 19.6% | 18.6% | 1,175 | 19.7% | 19.6% |
| 25% to 40% | 5,836 | 31.5% | 32.6% | 870 | 30.9% | 32.2% |
| Over 40% | 2,416 | 47.9% | 48.0% | 378 | 50.0% | 52.6% |

Largest gap in any group of 300 or more:

<!-- num -->
| Market | 2018 to 2020 (tuning) | 2021 to 2025 | 2026 |
|---|---|---|---|
| Game's first | 1.87 points | 1.95 points | 0.71 points |
| Team's first | 0.49 | 1.12 | 0.85 |
| Any touchdown | 0.73 | 1.11 | 2.61 |

The model is a little too modest about favorites. The 1.95 point gap comes from 510 player-games, where the likely range for the true rate is 16.2% to 23.1%, and the 2.61 point gap from 378, where it is 47.6% to 57.6%. Both ranges include our prediction, so both gaps may be luck. A correction was fitted and tested on 2025. Its gain of 0.003 had a range that crossed zero (-0.010 to +0.003), so it was not used.

## Acceptance criteria

<!-- num -->
| Criterion | Result | Number |
|---|---|---|
| Labels match across sources | Pass | 2,985 of 2,985 on team, quarter and scorer. One clock difference, settled by hand. |
| Every game's chances add up to 100% | Pass | All 2,451 backtest games, and every published file. A miss stops the run. |
| No use of later data | Pass on our tests | The data store returns only what was public by a given time, and tests check it. Known small leaks are listed under limits. |
| First scorer beats the simple method | Pass | 2021 to 2025: -0.080 (-0.101 to -0.057). 2026: -0.063 (-0.111 to -0.015). |
| Calibration within 1.5 points in groups of 300 or more, first touchdown | **Fail** for 2021 to 2025, pass for 2026 | 1.95 and 0.71 points. The miss is the over 15% group, 510 player-games. It has moved between 1.35 and 1.95 with small data fixes. The model was not adjusted to pass. |
| Same test, any touchdown | Pass for 2021 to 2025, **fail** for 2026 | 1.11 and 2.61 points. The 2026 group has 378 player-games. |
| Team part beats its baseline | **Not shown** | It won on the tuning seasons and ties after them. It ships because the page needs its timing and drive numbers, and it is no worse. By the strict rule that every part must beat its baseline, this one does not pass, and the line with our player shares would serve as well for the first scorer. |
| Team first against the market's own touchdown prices | Cannot be measured | No free prices. Against the closing spread and total it is a tie: -0.0003 (-0.0047 to +0.0043). |
| Profit against sportsbook prices | Cannot be measured | No free prices |
| Agrees with the simulator, league-average teams | Pass | Largest gap 2.2 points, on rushing touchdowns. No team gap over 2 points. |
| Agrees with the simulator, game by game | Cannot be measured | Waits for the simulator's team and player models |
| Weekly run within the time limit | Pass here, not yet seen on GitHub | Seconds here, against a 20 minute limit |
| File size under 100 KB per game | Pass | Largest 61 KB |

## What was tried and dropped, and what to be careful about

**Dropped**

- **Team efficiency ratings (EPA).** They did not clearly help on the 2018 to 2020 tuning seasons, so they were left out. They did help later, by 0.0040 (0.0010 to 0.0069) on 2021 to 2026. Adding them after seeing that would be choosing from the test, so they are the first candidate for the next version.
- **Red zone ratings and first 15 plays.** Both made the tuning seasons slightly worse.
- **A calibration layer.** No reliable gain on 2025.

**The test seasons are not fully untouched**

- Team results for 2021 to 2026 had been seen before four later changes: home field, the good and bad day spread, a fix for drives at the end of a half, and drive timing late in halves. The first two were chosen on tuning seasons, and the third was a bug.
- Some ranges searched for player settings were widened after test scores had been seen. The choices themselves used only 2017 to 2020.
- The first quarter correction of 0.967 was measured on 2018 to 2026, so its fit is not an independent test.
- Two fixes to player roles came from errors noticed in 2021 or later data: smaller roles after a long absence, and return specialists on the depth chart. Their settings were fitted on seasons to 2020.
- The switch from a Poisson to a binomial count for anytime was made late. The reason was that real counts vary less, and it was also checked on 2018 to 2020.
- The simple method was made harder in review, after the first results. The scorer lead for 2021 to 2025 fell from 0.142 to 0.080. The smaller number is the fair one.

The first truly clean test is the live record, which starts with the next graded games.

## Known limits

- **No price comparison.** Until prices are collected, any edge the page shows against a typed price is only our opinion. A big gap often means the book knows something we do not.
- **Closing lines.** The backtest uses the closing line and known inactives, so it describes a run just before kickoff. Earlier runs will be less accurate, and by how much is not measured. Some midweek settings, such as how often a rested player suits up, are set by hand because the data is too thin.
- **Inactive lists on game day.** The code that reads ESPN's live lists has not yet been used on a game day.
- **nflverse rewrites old files.** The backtest may see small corrections made after the games.
- **2018 and 2019 player results** use who took a snap in place of the inactive list. They are for tuning only.
- **Return touchdowns.** Books differ on who gets credit, so check the rules on the game page.
- **Weather** enters only through the betting total.
- **Sample size.** One season is about 285 games. Most differences between good models cannot be told from luck in one season.

## Decisions for Dean

1. **The Odds API, yes or no?** It is $30 a month, and can be cancelled after the past prices are saved. One month covers the first touchdown market for every game since 2023. Two months cover anytime as well. It would show whether the model is better or worse than the books. Without it, the model still runs, but that question stays open. Nothing has been bought and no account was made.

## Next steps

1. Watch the first scheduled runs and the first graded games.
2. If the paid plan is approved, compare with past prices and run the betting test.
3. Test the efficiency ratings as the next version.
4. Connect the simulator once its team and player models pass their backtest.

**Later list:** team first scorer including field goals, first touchdown of the second half, last touchdown, and a live update after the opening drive.

## Sources

- nflverse data: https://github.com/nflverse/nflverse-data/releases
- Schedules and closing lines: https://github.com/nflverse/nfldata
- DraftKings rules: https://massgaming.com/wp-content/uploads/DraftKings-House-Rules-6.1.23.pdf
- FanDuel rules: https://massgaming.com/wp-content/uploads/FanDuel-House-Rules-12.5.23.pdf
- Fanatics rules: https://massgaming.com/wp-content/uploads/Fanatics-House-Rules-10.10.24.pdf
- Caesars rules: https://www.caesars.com/content/dam/che/Gaming/the-book/caesarssportsbook_houserules.pdf
- BetMGM rules: https://massgaming.com/wp-content/uploads/BetMGM-House-Rules-3.28.25.pdf
- Kalshi contract: https://kalshi-public-docs.s3.amazonaws.com/contract_terms/NFL2TD.pdf
- Kalshi developer agreement: https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf
- The Odds API: https://the-odds-api.com/ and https://the-odds-api.com/historical-odds-data/
- Coin toss choices: https://www.startribune.com/minnesota-vikings-kickoff-receive-defer-nfl-statistics/601542546

# NBA simulator report

Written 2026-12-25. The simulator plays an NBA game possession by possession, 10,000 times in about 5 seconds, and gives every player a full distribution for points, rebounds, assists, threes, steals, blocks and the usual combinations. Nothing here is on the site yet.

## Result

Tested on this season (2026-10-20 to 2026-12-23), which no setting was fitted on. The test was run twice, see "Read these numbers with care".

**Props against DraftKings' last listed line and price.** 26,966 props from 280 games, the same ones for everyone. Brier score, lower is better; always saying 50% scores 0.250.

| Prop | Props | Simulator | Current site model | DraftKings |
|---|---|---|---|---|
| Points | 3,665 | 0.2533 | 0.2603 | 0.2490 |
| Points + rebounds | 3,576 | 0.2545 | 0.2584 | 0.2494 |
| Rebounds | 3,470 | 0.2515 | 0.2545 | 0.2470 |
| Points + rebounds + assists | 3,091 | 0.2549 | 0.2595 | 0.2496 |
| Points + assists | 3,028 | 0.2555 | 0.2616 | 0.2495 |
| Threes | 2,964 | 0.2469 | 0.2506 | 0.2428 |
| Rebounds + assists | 2,946 | 0.2531 | 0.2544 | 0.2484 |
| Assists | 2,744 | 0.2543 | 0.2561 | 0.2460 |
| Steals | 1,030 | 0.2329 | 0.2372 | 0.2328 |
| Blocks | 452 | 0.2349 | 0.2378 | 0.2346 |
| **All** | **26,966** | **0.2519** | **0.2560** | **0.2470** |

- It beats `props-model.js` on all ten props. Counting each game as one unit, the lead is 3.8 standard errors.
- It does not beat DraftKings, by 5.6 standard errors. Betting every disagreement would have lost 5.0% per bet, and 3.3% when the gap was over 10 points. **There is no betting edge here.**
- Its raw chances at the book's line are too confident: props it called 27% went over 42% of the time. Learned day by day, only about 10% of its disagreement with the book is worth believing. Blended that way it scores 0.2471, level with the book and calibrated within about 1 point in every bucket of 100 or more.

**Ranges.** For players simulated at 12 or more minutes (8,432 player games per prop), the 80% range held 79% to 82% of results and the 50% range 50% to 52%, on all ten props.

**Games.** Scores are aimed at the closing line, so they match it and add nothing to it: the margin missed by 10.97 points against 10.91 for the line, the total by 14.20 against 14.17.

## Data

| Source | What | Checked |
|---|---|---|
| [SportsDataverse](https://github.com/sportsdataverse/hoopR-nba-data) release files | Play-by-play with substitutions, box scores, schedules | 2022-23 to now, about 1,320 games a season, 453 this season through 12-23. CC BY 4.0: credit "Data: SportsDataverse (sportsdataverse.org), CC BY 4.0" |
| ESPN core API | Closing spread and total | 4,413 of 4,415 finished games since 2023-24. Only one game of 2022-23, so that season is used for player history alone |
| `data/lines` | DraftKings player lines **with prices** | 280 games since 2026-11-12. ESPN serves none for the two older games tried |
| stats.nba.com, cdn.nba.com | Not used | Blocked from this environment, and the sources above cover what is needed |

NBA props have prices, which NFL props do not, so the book itself can be graded here. Five games of 2025-26 whose box scores do not add up to a full game are skipped. No free archive of dated NBA injury reports was found; see the next section for what the backtest assumes.

For 2026-27 the league announced officiating emphasis (push-offs, illegal screens, off-ball contact) and no change to clock, foul or overtime rules ([Bleacher Report](https://bleacherreport.com/articles/25513499-explaining-nba-rule-changes-2026-27-season-including-nba-cup-bracket-format)). Fouls are up from 20.0 to 21.3 a team. Each player's own foul and free throw rates follow that, but the simulator is still 0.9 fouls low.

## How it works

1. **`features.py`** walks through games in tip order. A game is known only 3.5 hours after its tip, so nothing from the same night leaks in. Tests cover this.
2. **Minutes.** Decision trees since 2026-12-30 (see below), from recent minutes, season minutes, starts and which teammates are out or back, with a separate chance of not playing at all. The regression before them missed by 4.59 minutes for regulars on 2025-26 against 4.78 for the site's formula (first version; fitted on the two seasons before).
3. **Rates.** What a player does per minute, fading by half over 30 games; shooting percentages fade over 80. The amounts were chosen on earlier seasons.
4. **`engine.py`** plays the game. Five men a side are on court, following real substitution patterns in two-minute steps. Each possession takes time, then ends in a turnover, a shot or free throws, with fouls, the bonus, rebounds, assists, steals, blocks, overtime and late fouling. Every event goes to a man on court, so player numbers always add up to the team's.
5. **`project.py`** runs short trials to aim the score at the closing line and to check that each player gets his own share.

What the data changed:

| Finding | Effect |
|---|---|
| Leads shrink. A team ahead gives back 9 to 13% of its lead in the next quarter | Without this the margin spread was 16.3 points against a real 14.0 |
| Starters sit in blowouts: a starter's fourth-quarter minutes fall by 6% early in the quarter to 87% at the end once the lead passes 20 | Built in from three seasons of substitutions |
| Recent play says more than season averages for shots and passes, less for shooting percentages | Points error (CRPS) down 1.3% on 2025-26 |
| Sharing each possession among five men short-changed stars by 2.6 points | Corrected in the trial runs. PRA error down 2.6% on 2025-26 |
| Opponents' habits (turnovers forced, fouls, threes, rebounds) | Kept, but the gain is tiny: 0.3% at best. Since 2026-12-30 part of the rate trees |

## Read these numbers with care

- **The test season was used twice.** The first run scored 0.2545 against 0.2560 and was not clearly better. It showed assists were weak, which led to the star correction above. That correction was built and judged only on 2025-26, then the test was run again. Games from 2026-12-24 on are the clean test.
- **Who was out is taken from the box score.** Players listed as injured, resting or suspended are treated as known before tip; benched players are not. Late scratches the public did not know about would make this slightly flattering. The current model gets the same help and a little more, because it is also told about benched regulars.
- **Season settings** (league averages, minutes model) are fitted on 2023-24 to 2025-26, so the 2025-26 figures flatter the model a little.
- Prices are DraftKings' last listed ones. They look like closing prices, but ESPN does not say when they were set.

## With starting lineups announced

Teams name their starters about 30 minutes before tip. The simulator uses all ten when they are known, and otherwise projects from past starts.

| | Without | With |
|---|---|---|
| Minutes miss, 2025-26 (189 games) | 4.81 | 4.69 |
| PRA error (CRPS), 2025-26 | 4.401 | 4.370 |
| Brier, 2026-27 props | 0.2519 | 0.2514 |
| Current model / DraftKings, same props | 0.2560 / 0.2470 | 0.2560 / 0.2470 |

A small gain. Steals got worse on 2026-27 and blocks on 2025-26, both within noise. It still does not beat the book (4.7 standard errors), and this was the third run on the test season.

## Favorites covered too often (fixed 2026-12-25)

Simulated favorites covered the spread 51.8% of the time in 2026-27, although every game was aimed at its line on average. Real favorites covered 49.9% in the three tuning seasons. Two causes:

- Teams behind late kept fouling until they were down 9, then stopped. Finals of 9 or 10 points came up in 14% of games against a real 9.4%. The chance of a deliberate foul now falls with the deficit (`grab_fade`).
- Real fourth quarters pull leads back about twice as hard as earlier ones, up to a lead of about 10 (`comeback_late`, `late_cap`).

Fitted by hand on 2023-24 to 2025-26, then run once on the 453 games of 2026-27 with a line:

| 2026-27 | Before | After | Real |
|---|---|---|---|
| Favorites cover | 51.8% | 50.1% | 47.5% |
| Finals of 9 or 10 points | 14.6% | 9.7% | 9.4% (tuning seasons) |
| Spread of margins around the line | 14.2 | 13.8 | 14.0 |
| Brier, covering the spread | 0.2497 | 0.2489 | |
| Brier, winner | 0.2102 | 0.2106 | |
| Brier, 26,966 props, lineups in | 0.2514 | 0.2511 | DraftKings 0.2470 |

This was the fourth look at 2026-27. Finals of 4 to 6 points are now a little too common, 18% against 15%.

## Day-to-day players could not sit out (fixed 2026-12-26)

A team's eight likeliest players always got in, so that a side never runs out of men. A player's injury status was mixed into that ranking, so a day-to-day starter given an 85% chance could play in every simulated game. On 2026-12-26 the Wizards' file showed Kyshawn George and Anthony Davis at 100%. Injuries are now drawn first, and the eight are taken from those who can play. Rerun that afternoon, the two came out at 86%, and teammates pick up the minutes when one sits.

Games without a listed player are simulated exactly as before, seed for seed. The backtest has no such players, because it treats injuries as known, so its numbers don't change. The 85%, 60% and 35% themselves are still guesses (doubtful was set from the NBA's reports on 2026-12-30). To replace them, every run saves the injury reports it saw since 2026-12-26 (`health` in `past/`), and `python -m nba.health` shows how often each status really played, taking the newest report from at least two hours before the tip. Refit a chance at about 150 cases.

## Playoff minutes (2026-12-26)

In the playoffs starters play more and the bench plays less, and the minutes formula did not know it: starters came out about 1.7 minutes low. Playoff games now get a small correction on top of the usual formula, fitted on past playoff games (`playoffs` in `nba/params/players.json`). Regular season and play-in games are unchanged.

Tested on every game of two playoffs, each fitted on earlier seasons only, 4,000 simulations. The marks were written first. **It missed one of them narrowly.**

| Playoffs | Minutes miss | PRA CRPS | Standard errors | PRA 80% range held |
|---|---|---|---|---|
| 2025, 84 games, no lineups | −4.5% | −2.1% | 3.3 | 77.6% to 78.3% |
| 2025, lineups | −4.1% | −1.4% | 2.3 | 77.2% to 77.8% |
| 2026, 85 games, no lineups | −6.5% | −2.4% | 4.2 | 78.4% to 79.1% |
| 2026, lineups | −5.9% | −1.2% | 2.4 | 78.8% to 78.4%, **missed** |

- Marks: minutes miss 3% lower, PRA (points + rebounds + assists) better by 2 standard errors, no role group more than 1% worse, and the range no further from 80%.
- An earlier run of the same code at 1,000 simulations fell just short on PRA for 2025 with lineups (1.9 standard errors).
- Both playoffs had already been looked at with another minutes model, so the 2027 playoffs are the first clean test. It was not graded against prices.

## A minutes model that knows who is newly out (2026-12-30)

The old formula gave the bench too little when a regular had just gone out (a sixth to ninth man at his position played 1.0 to 1.3 minutes more than we said), gave a regular too little in his
first games back (+0.5 to +1.2), and gave the usual five too little when nobody was missing (+0.7). Decision trees (`nba/minutes.py`, fitted by `nba/fit_minutes.py`) now set the minutes from 28 facts,
among them who is newly out and who has been out a while, by position, who came back, a man's rank on his team, how long he was away and the spread. Making a side add up to 240 is as before.
The playoffs keep the old formula and its correction.

Trees were chosen on 2024-25 and 2025-26, then looked at once on 2026-27. Each season's trees knew earlier seasons only. Old formula against trees, 400 simulations, negative is better:

| | Minutes miss | PRA CRPS | Standard errors |
|---|---|---|---|
| 2025-26, every second game | 4.61 to 4.45 | −0.78% | 4.4 |
| 2025-26, lineups | | −0.60% | 3.4 |
| 2026-27, 466 games | 4.47 to 4.31 | −0.68% | 3.6 |
| 2026-27, lineups | | −0.46% | 2.6 |

- No prop type was worse by 2 standard errors in any run. The nearest was blocks on 2026-27 (+0.32%, 1.8).
- Brier at DraftKings' closing line, 46,893 props of 2026-27: 0.2530 to 0.2525 (1.0 standard error), and 0.2515 to 0.2510 with lineups. DraftKings: 0.2467. So we are closer, and still behind the book.
- Scores hardly move. The spread of a man's minutes is 3% narrower, as the misses are.
- All of it knew who sat out. 2026-27 had been looked at before for other changes. The pull toward the line (`trust.json`) wasn't refitted.

**Doubtful players** now get a 5% chance to play instead of 20%. In the NBA's own reports from 19 October to 25 December 2026 they played 3 of 35 times a day before the game, 1 of 45 six hours before and
0 of 44 three hours before. Questionable (57 to 59%) and probable (85 to 92%) hold up. For the minutes of his teammates, a man who will more likely sit than play now counts as out. Someone listed as out but due
back by the game keeps 20%.

**Tried and dropped: more for high-volume players.** Men we give 4.5 or more assists get 4 to 8% more a minute than we say, scorers of 18 or more 3 to 4%, and the best at steals 6 to 9% fewer. Trusting a man's
own shot counts sooner and stretching rates away from the average fixed those averages on 2024-25 but not the accuracy (PRA −0.07%, under 1 standard error).

## Rates that change with who plays and against whom (2026-12-30)

A man's rate a minute used to be his own history, whoever else played. Decision trees (`nba/rates.py`, fitted by `nba/fit_rates.py`) now multiply it by what they expect today, for shots, free throws, assists, blocks, rebounds and
turnovers. Their facts are those of the minutes model, his rates, his team's, what the missing men usually do, what the opponent gives up, and the total. The engine's own opponent effects are off where the
trees are used, because the opponent is among their facts. Steals keep the old rate (they came out a little worse), and so do the playoffs, with the old opponent effects.

Marks were written first. The trees of each season knew earlier seasons only. This exact version against the one with only the new minutes, 400 simulations, negative is better:

| | PRA CRPS | Standard errors | Brier at DraftKings' close |
|---|---|---|---|
| 2024-25, every second game | −0.46% | 4.0 | |
| 2025-26, every second game | −0.46% | 4.1 | |
| 2025-26, the other half | −0.39% | 3.6 | |
| 2025-26, lineups | −0.41% | 3.7 | |
| 2026-27, 466 games | −0.57% | 4.7 | 0.2525 to 0.2515 (3.1 standard errors) |
| 2026-27, lineups | −0.54% | 4.5 | 0.2510 to 0.2500 (3.3) |

- **One mark was missed:** blocks on half of 2024-25 were worse (+0.45%, 2.1 standard errors). In the other five they were better, and on the untouched half of 2024-25 they
  were level (+0.02%, 0.1; PRA there −0.33%, 3.0), so they stayed in.
- DraftKings' closing line has 0.2467, so we are still behind the book. The best share of our chance beside it on 2026-27 rose from 0.14 to 0.18, and from 0.20 to 0.24 with lineups. `trust.json` (0.10 and 0.16) wasn't changed.
- At the books' openers, 36 hours ahead and not knowing who sits (458 games of 2026-27, 46,257 props): Brier 0.2495 to 0.2492 (1.3 standard errors). Rebounds were better (2.5) and assists worse (2.2) there. Our own opening
  spreads and totals miss by as much as before (14.47 and 18.37 on 466 games of 2026-27; 14.50 and 18.37 before 30 December).
- All of it knew who sat out. 2026-27 had been looked at before for other changes.

**The league passes more.** On 2026-27 the simulator gave everybody 4.3% too few assists, because assists per basket rose from 0.637 to 0.654 and the engine's share of assisted baskets was fixed. That share now follows
the league's last few hundred games (`State.assisted`; 0.627 is the level that is right for 2024-25). Marks first, though the levels of the three seasons had been seen. On top of the rates above: assists CRPS on 2026-27 −0.28%
(2.2 standard errors), on the two halves of 2025-26 +0.06% (0.5) and −0.13% (1.2), PRA the same, and the Brier score of assists at DraftKings' close on 2026-27 better by 0.0023 (3.9). About 1.5% of the gap is left.

**What he has done lately.** The rates trees now also see each man's last 5, 10, 20 and 60 games, and one more set of trees, fitted on points at those rates, moves both shooting percentages (`nba/params/points.json.gz`). Shot attempts
alone (−1.3% squared error) hardly moved points, because a man who shoots more lately shoots a little worse; that version was dropped, and this one was written down with its marks before its replay. On top of everything above, trees fitted
only on earlier seasons:

| Season | Games | PRA CRPS | Points | Assists | Threes |
|---|---|---|---|---|---|
| 2024-25 (two seasons to fit on, run after the marks were met) | 1,236 | −0.25% (3.5) | −0.19% (2.5) | −0.02% (0.3) | −0.27% (3.1) |
| 2025-26 | 1,231 | −0.21% (2.9) | −0.23% (2.9) | −0.29% (3.4) | −0.15% (1.8) |
| 2026-27 | 466 | −0.25% (2.1) | −0.31% (2.4) | −0.18% (1.3) | −0.26% (1.8) |

No type got worse by 2 standard errors. The Brier score at DraftKings' close on 2026-27 went from 0.2511 to 0.2507 (1.3), with starters known from 0.2500 to 0.2494 (2.0, this one against the version before the assists change); DraftKings has 0.2467.
At DraftKings' openers, with nobody known to be out, 0.2491 to 0.2485 (2.9). Average misses on margins and totals are level.

## First games, steals and who starts (31 December 2026)

Marks were written first. Trees and weights for each test season come from the seasons before it, 36 hours before the tip, aimed at our own openers with the real line hidden, who sat out known.

**First games.** The minutes trees had never seen a man's first three games of a season, because the fit left them out, and gave poor answers there. They are fitted on them now, with five more facts about his role
(`features.Player.role`). **Steals.** The share of turnovers that are steals fell, and the engine's was fixed. It now follows the league's last few hundred games (`players.steals`). CRPS of both together, negative is better:

| | PRA | Points | Rebounds | Steals | Too many steals |
|---|---|---|---|---|---|
| 2024-25 and 2025-26, two seeds, 2,469 games | -0.15% (z -4.1) | -0.11% (-3.4) | -0.14% (-4.1) | -0.07% (-2.1) | 4.3% to 0.8% in 2025-26 |
| 2026-27, 491 games, second check | -0.38% (-3.6) | -0.24% (-2.7) | -0.22% (-2.0) | -0.45% (-3.1) | 8.2% to -0.1% |

- Nearly all of the gain is in first games: PRA -2.0% (z -5.1) in a man's first three of a season, -0.03% (-1.2) after that. No type got worse.
- **Who starts** before lineups are out comes from trees too (`minutes.starting`), only for the chance shown and the first basket. Brier 0.070 to 0.048 on 2025-26; men we gave 60 to 80% started 62% of the time before and 72% now.
  The log score of who made the first basket is better at z 6.1 on two seasons. In the simulated games it helped no prop, so they keep the old starters.
- Tried and dropped: a rolling level for blocks, offensive rebounds and game totals, faster or slower fading after a change of role or team, what a man did without the teammate who is out (real, but a tenth of what was asked),
  rebounds by misses available, rate trees that see first games.
- `rating.replay` no longer shows the simulator the game's own total. That moved the weights of the openers a little and their results not at all.

## Known gaps

- Offensive rebounds are 4 to 6% too low and defensive ones as much too high. Following the league there didn't help any prop.
- Stars are still about 1 point low and heavy minutes about 2.7 minutes high (the few players simulated at 36 or more).
- Overtime comes up in 3.8% of games against about 4.7% in regulation ties. The endgame is too simple.
- Totals spread 18.2 points against a real 17.9 over three seasons (19.0 before 31 December 2026).
- Nobody leaves hurt in the first minutes: 0.4% of regulars play under 10 minutes, and hardly any simulated ones do.
- Quarter props are not exported.
- Games without a betting line are simulated from player rates alone and have not been tested.

## Commands

```
pip install -r sim/requirements.txt
python -m nba.ingest --seasons 2023 2027      # about 3 minutes the first time, seconds after
python -m nba.features && python -m nba.shape && python -m nba.fit
python -m nba.ingest --seasons 2022 2026 && python -m nba.fit_minutes          # the trees for minutes and who starts
python -m nba.fit_rates          # the rate trees, after the minutes
python -m nba.fit_spread         # how far minutes spread, after the minutes trees
python -m nba.strength && python -m nba.rating          # lineups and ratings in our own spread and total, after all of the above
python -m nba.backtest 2026 --every 7 --sims 200          # tuning season, half a minute
python -m nba.backtest 2027 --sims 1000 --out nba/cache/test_2027.parquet
python -m nba.grade nba/cache/test_2027.parquet           # against DraftKings and the current model
# add --lineups to a backtest to run it as if both lineups were out
python -m pytest nba/tests
```

## Live runs and the page

`python -m nba.live` simulates every game that has a betting line: 36, 10 and 3 hours before the tip, and once more when ESPN marks both starting fives, looked for every four minutes from 34 minutes before. If they never appear, it runs again 12 minutes before the tip. `.github/workflows/nba-run.yml` starts it hourly in its own queue, and it only writes `data/sim-nba/`.

What goes in: SportsDataverse box scores (plus ESPN's for games they don't have yet), ESPN rosters, injuries and lines, and DraftKings' props from the site's own job. A rebuilt box score from ESPN matched the release file on every number for one game.

- Chances are pulled toward DraftKings' price: 10% of the gap is ours, 16% once lineups are in. Both come from the 2026-27 test. Shown that way, the 26,966 test props score 0.2471 against 0.2470 for the price itself and 0.2560 for the older model. So the page matches the book and does not beat it.
- After the pull, the 80% ranges of props with a line hold 83.1% (points 84.2%), so they are slightly wide.
- One game's average has to land on its line, so live runs aim with 5,000 sims in the last round, not 250.
- "Day-To-Day" players get an 85% chance of playing if DraftKings offers their props, 35% if it only offers their teammates', and 60% if it has no lines yet. These are guesses: no free source keeps old injury reports.

Each run also stores 24 of its 10,000 games event by event for the page's replay, with a typical game, an upset, a shootout and a blowout named. The chance of winning in a replay comes from how all 10,000 games ended, given the lead and the time left. The file is about 40 KB.

`python -m nba.record` grades finished games from the last file before the tip. `python -m nba.sample` makes two invented games for the page tests.

## Edges against past odds

Built 2026-12-25 (`nba/edges.py`). ESPN keeps each game's closing prices: 4,413 games from 2023-24 to 2026-27 have a spread, total and moneyline price from one book. Every second one was simulated 3,000 times, aimed at that book's line as on the site, and each bet with an expected gain was graded.

| | Bets | Expected per $1 | Got per $1 | 95% range |
|---|---|---|---|---|
| Spreads | 831 | +2.4¢ | −5.0¢ | −11.6 to +1.5 |
| Totals | 515 | +1.8¢ | −2.9¢ | −11.2 to +5.4 |
| Moneylines | 1,006 | +7.3¢ | −11.9¢ | −22.3 to −1.5 |

- Taking every bet blindly returned −4.5¢, −4.5¢ and −5.6¢. The edges did no better, and worse on moneylines, where most were long shots. Books shade those prices more than an even split of their cut assumes.
- 2026-27 alone came out ahead in all three, on 195 bets, with ranges that all include a loss.
- At Dean's request the game page shows the edge all the same, under a warning that gives this result.
- **Tracked live from 2026-12-25.** Each run saves every bet with an expected gain, with its price, before the tip (`bets` in `data/sim-nba/past`). `nba/record.py` grades them the next morning and the Track record page shows the total. The groups were fixed beforehand: all bets, each market, and clear favorites to win (the book says 60% or more). The last group went 35-10 in the past test (+14.9¢, range −3.5 to +33.4) and was picked out after seeing the results, so only live games can confirm it.
- The simulator was tuned on 2025-26, so this test is kind to it if anything.

## First basket and double-doubles

Built 2026-12-26 at Dean's ask. Tuned on 2023-24 to 2025-26, then scored on 453 games of 2026-27 (`python -m nba.specials 2027`), as if both lineups were out. The marks below were written down first.

**First basket** (`nba/first.py`). Every first basket but one since 2022-23 went to a starter. A starter's chance is his side's chance times his share of it. The side's chance comes from who jumps and the spread: the team that shoots first scores first 64% of the time. His share comes from his shots in the first four minutes, how often he made his team's first basket before, and how well he shoots. The simulated games only decide who plays, because their opening minutes look like any others; who of them starts comes from `minutes.starting` until lineups are out.

**Double-doubles** (`nba/double.py`). Counted in the simulated games, then stretched slightly, because real ones came in a little more often than simulated ones (8.3% against 7.6%).

| Mark, on 2026-27 | First basket | Double-doubles |
|---|---|---|
| Log loss better than a simple guess by 2 standard errors | Passed: +0.036 ± 0.013 a game over 10% each | Passed: +0.024 ± 0.003 a player over his own past rate |
| Every bucket of 150 or more within 2 points or 2.5 standard errors | Passed, furthest 1.9 | Passed narrowly: said 34%, happened 28%, 2.3 |
| Against DraftKings' closing price with its cut removed | +0.009 ± 0.007, level | −0.004 ± 0.002, worse |
| Return on bets we expected to gain | +5.8¢ ± 12.0 on 622 | −21.4¢ ± 7.2 on 1,388 |

- DraftKings keeps about 15% on first baskets and more on double-doubles. Betting every one returned −13.8¢ and −34.6¢ per $1. **There is no proven edge in either.**
- Double-doubles with a price are therefore shown at 20% of the way from the book's chance to ours, which scored the same as the book. That weight and the size of the cut were read off 2026-27 itself, so only later games can confirm them. First basket chances are our own.
- Prices come from ESPN's `propBets` feed, provider 100, which keeps them for finished games back to April 2026.
- DraftKings' [house rules](https://massgaming.com/wp-content/uploads/DraftKings-House-Rules-8.18.25.pdf) (August 2025): a player who doesn't start is refunded, and free throws are not field goals. So the price assumes he starts.
- Before lineups are out, chances given that he starts are as good (said 10.0%, happened 10.0%, every bucket within 1.6), but players we were sure would start did so 98% of the time, and those at 91% only 77%. The page says "may not start" below 95%, and always that starters aren't confirmed.
- Live, `first.json` holds what every player did up to last season, and each run adds this season from the play-by-play file (10 MB). If that download fails, games go out without first basket chances.
- Both are in the saved picks (`first_basket`, `double_double`) and graded each morning. Refit in October with `python -m nba.first`, after adding the finished season to `SEASONS`.

## Next

1. Fit the day-to-day chances once `python -m nba.health` shows about 150 cases for a status.
2. Quarter props.

## Four known faults, tested on 2026-12-27 and left alone

Our numbers miss part of what a defense allows, and starters' minutes in some games. Each fix was fitted on two seasons and judged on seasons it hadn't seen, on real closing lines, with the marks written first.
Changes are in CRPS, lower is better.

| Fix | Result on unseen seasons |
|---|---|
| Blocks: weight 0.7 on what the opponent allows beside players' usual | Block forecasts 0.14% worse (z 1.5) in 2025-26 and 2026-27, though the average miss went away |
| Rebounds, the same way | Not built: the simulator already has all but about half a percent of a man's rebounds |
| Starters after three days off or more, +0.5 minutes | Not built: only +0.08 in 2023-24 |
| Starters in games with a spread past 7, a minute less per 5 points | Their minutes 0.45% better (z -2.5), but their points 0.21% worse (z 2.2) and the margin 0.65% worse (z 2.0) in 2023-24 and 2026-27 |

A few percent on a man's average is lost in the luck of one game, so these need something that also changes how well he plays, not another shift. Don't try them again without new data.

## Our own opening lines (`nba/rating.py`, `openers/nba.py`)

Added 2026-12-27. A spread, total, moneyline and every player prop, made 36 hours before the tip without any book's number, and compared with the books' lines
afterwards. The spread and total mix a team rating, built from results alone, with a simulation that isn't aimed at a line. The simulator is then aimed at those
two. The mix was fitted on 3,957 games from 2023-24 to 2025-26 and tested on 2026-27, with only what was known 36 hours ahead and without saying who would sit out.

| 2026-27, 458 games | Ours | DraftKings' opener | DraftKings' close |
|---|---|---|---|
| Spread, typical miss (root mean square) | 14.53 | 14.29 | 14.11 |
| Total, typical miss | 18.40 | 18.40 | 17.79 |

When DraftKings moved a line, it moved toward ours 64% of the time for spreads (346 moves) and 58% for totals (398).

**Props** against DraftKings' opening lines and prices as ESPN keeps them, 288 games from 12 November, 29,259 props:

| | Ours | Opener |
|---|---|---|
| Brier at the opening line | 0.2496 | 0.2472 |

Bets at the opening price with an expected profit of 3% or more: 15,749 bets, +0.8% per unit, 95% range −1.7% to +3.3%. That is no proof of a profit. If the players who
would sit out are assumed known, it is +2.6% (±2.4%), so news is worth more than anything else here. Lines moved toward ours 64% of the time.

Split by edge, our chance minus the one the price implies. These cuts were looked at after the fact, so they are leads, not marks:

| Edge | Bets | Return per bet | We said | Won |
|---|---|---|---|---|
| 2% or more | 14,779 | +1.1% ± 2.6 | 60.5% | 53.6% |
| 4% or more | 10,606 | +2.0% ± 3.0 | 62.2% | 54.2% |
| 6% or more | 7,427 | +3.7% ± 3.5 | 64.0% | 55.0% |
| 10% or more | 3,366 | +6.3% ± 5.2 | 67.8% | 56.3% |
| The day's 10 biggest, one a player | 410 | +14.1% ± 17.5 | 67.5% | 53.7% |
| The day's 25 biggest | 1,014 | +4.6% ± 8.8 | 64.5% | 51.4% |

These results lean in our favor: ESPN's box score leaves out some players who missed the game, so the test knew a little more than we will. The openers' own daily
tracking is the clean test, with the marks for a bet fixed before the first result.

**Did DraftKings move our way by the close?** Same bets, added 2026-12-27. The last column takes the closing price, without the book's cut and moved to the opening line,
as the true chance. It is far steadier than results.

| Edge | Moved toward us, of the bets that moved | Edge over the fair opening chance | Moved by | Return if the close is right |
|---|---|---|---|---|
| 2% or more | 70% | 10.7 points | +2.3 | −1.9% ± 0.5 |
| 5% or more | 74% | 13.4 | +3.0 | −0.6% ± 0.6 |
| 10% or more | 80% | 18.1 | +4.3 | +1.9% ± 1.1 |
| The day's 10 biggest | 83% | 21.3 | +5.8 | +5.5% ± 1.8 |
| The day's 25 biggest | 82% | 17.4 | +4.5 | +2.7% ± 1.1 |

So the edges point the right way but are about four times too big. Part of the gain is hindsight: in the 56 games where no recent player was missing from the box score,
the share that moved our way holds (86% for the top 10), but the return falls to +1.8% ± 1.9 for the top 10 and +0.1% ± 1.1 for the top 25.

**A correction for edges that are too big.** Added 2026-12-27; plan and marks were written first. The corrected chance is the book's fair chance moved 0.331 of the way to
ours, in log odds. Fitted on the 288 games above; a weight per stat, a stronger cut for big gaps and a recalibration without the book's price did no better. Tested once on
170 games it had never seen (20 October to 11 November, 17,006 props):

| Raw edge | We said | Corrected | Won |
|---|---|---|---|
| 2 to 6% | 57.2% | 52.3% | 52.7% ± 2.2 |
| 6% or more | 65.9% | 55.4% | 55.3% ± 2.1 |
| 15% or more | 74.3% | 58.8% | 55.1% ± 3.9 |

Brier: ours 0.2509, corrected 0.2453, opener 0.2465. The biggest edges stay too high. Bets with a corrected edge of 2% or more returned +5.1% ± 5.9, but −0.8% ± 1.4 if the
closing price is right, and a weight fitted to the close would be 0.12 to 0.21. So the size of the edge is fixed better than before, and a profit still isn't shown.
The openers track both edges. The marks for a bet and the daily top lists still use the raw one.

## Who plays, in the spread and total (30 December 2026)

A rating made from results can't know that a star is out tonight, and the simulation only moved the spread by about 1.6 points when Nikola Jokic sat. `nba/strength.py` gives each
player a worth a minute from his box score and adds how tonight's lineup differs from the ones the team has been playing. The weights were fitted on closing lines of earlier
seasons, never the game's own. Regular season games, everyone's availability known, made with results up to 36 hours before the tip (root mean square miss in points):

| Season | Games | Spread, to the close | Spread, to the result | Total, to the close | Total, to the result |
|---|---|---|---|---|---|
| 2025-26 (fitted on 2023-24 and 2024-25) | 1,225 | 3.62 to 2.62 | 14.22 to 14.05 | 4.27 to 3.52 | 18.87 to 18.67 |
| 2026-27 so far (fitted on the three before) | 466 | 3.49 to 2.60 | 14.52 to 14.26 | 4.33 to 3.56 | 18.38 to 18.17 |

The weights of single stats aren't meaningful one by one, because they move together. Used by Build a Line since 30 December and by the openers since 31 December.
Refit with `python -m nba.strength` (about three minutes).

**In the openers, with threes evened out (31 December 2026).** A team that has been hot or cold from three pulls our total with it, and the book mostly ignores that. So the ratings are also kept from scores with
65% of each night's three point luck taken out, and the total moves toward those (about half the difference). The replay now hides the game's own line from the minutes too. Same games as above, before to after:

| Season | Spread, to the close | Spread, to the result | Total, to the close | Total, to the result |
|---|---|---|---|---|
| 2025-26 | 3.61 to 2.62 | 14.19 to 14.02 | 4.28 to 3.29 | 18.87 to 18.57 |
| 2026-27 so far | 3.45 to 2.52 | 14.55 to 14.28 | 4.34 to 3.45 | 18.39 to 18.16 |

- That is with every absence known. With only long absences known the spread is level with the old one against results, so the gain depends on the news we have when the line is made.
- Player props, replayed on 491 games of 2026-27 and 408 of 2025-26 before threes were added: 0.1% better on points, rebounds and assists (z 1.8 and 1.0), so no proven change.
- Travel, games in a row, team home courts, altitude, free throw luck and faster ratings were tried and left out: they don't help against results.
- Playoff games weren't in the fit. Their totals get a step of their own (-9.5 points), taken from past playoffs.

## Narrower minutes, foul trouble and quieter nights (31 December 2026)

Simulated minutes swung far too much for regulars, because their spread was fitted on all real misses and the engine then added foul-outs, blowouts and overtime on top. Three times
too many players fouled out. High marks such as 35 or more points came up too often. What changed, all of it fitted by comparing simulated with real misses:

- **Minutes.** A new curve of the spread by level (`nba/fit_spread.py`), wider for a man whose expected minutes are far from his usual, whose last games differ, or whose teammates are newly out.
- **Foul trouble.** A coach mostly sits a man who has one foul more than the quarter's number (five early in the fourth), and a man with four or five fouls is careful. The size was set to match substitutions in 2024-25.
- **Whoever shoots well plays longer.** Real reserves make about a third fewer points a shot when they play 10 minutes less than expected than when they play 10 more. Stars hardly differ. The engine now links the two.
- **Quieter nights.** At the minutes a man really plays, his shots and his shooting vary little beyond luck. That noise is much smaller, with a shared part for all he does.

Chosen and fitted on 2024-25, then run once on all of 2025-26 with trees that hadn't seen it (1,227 games, 1,000 simulations, absences known, aimed at the closing line). Men at 12 minutes or more; the error of the
whole range (CRPS), z with a game as one piece of evidence:

| | 2025-26 | 2026-27 (491 games, curves refitted on both seasons) |
|---|---|---|
| Points, rebounds, assists | -0.19% (z -3.8) | -0.16% (z -2.1) |
| Points | -0.29% (-5.3) | -0.20% (-2.4) |
| Points, 32 minutes or more | -0.78% (-5.6) | -0.47% (-2.1) |
| Rebounds | -0.06% (-1.0) | -0.22% (-2.3) |
| Assists | -0.15% (-2.1) | -0.21% (-1.9) |
| Threes | -0.05% (-0.8) | +0.04% (0.4) |
| Steals, blocks | +0.03%, +0.02% | +0.06%, +0.12% |
| 30+ points, men at 28 minutes or more: said before, says now, happened | 11.7%, 10.1%, 9.8% | 11.4%, 9.9%, 8.5% |
| 35+ points | 9.4%, 7.7%, 7.0% | 8.5%, 6.8%, 6.2% |

At DraftKings' closing lines nothing moved: Brier 0.25020 to 0.25017 on 49,568 props, and 0.24652 to 0.24643 after the pull (z -1.8). So this mends the ladders and the high marks, not the main lines.

Tried and left out: a separate spread up and down for each level of minutes (no better than one shape), smaller noise in assists and rebounds for stars, wider noise in threes and free throws, and a pull toward the book by minutes
(we deserve about 0.31 below 24 minutes and 0.14 from 30, but learned only from earlier games it did no better than one number).

With both starting fives known the gain is about half as large (points, rebounds, assists -0.12%, z -1.4, on 411 games of 2025-26). Playoff minutes go by the older formula and miss by more, so their curve is 1.25 times as wide.

**Together with the first games and steals (section above).** The two changes were tested apart, then joined, and what depends on the other part was refitted: the spread curves on the new minutes trees, then `strength.json` and `opener.json`.
`nba.fit_spread` now simulates each season with trees fitted on the seasons before it, and starts from a flat curve, so the shipped numbers can be made again. Joint replay against the code before both, two seeds, absences known, aimed at the closing line,
2025-26 with settings fitted on earlier seasons only:

| CRPS | 2025-26 (1,232 games) | 2026-27 (491 games, second check) |
|---|---|---|
| Points, rebounds, assists | -0.32% (z -5.1) | -0.70% (z -5.8) |
| Points | -0.36% (-6.6) | -0.66% (-6.4) |
| Rebounds | -0.11% (-1.8) | -0.35% (-3.3) |
| Assists | -0.10% (-1.6) | -0.20% (-2.0) |
| Threes | -0.13% (-2.7) | -0.23% (-3.0) |
| Steals | -0.35% (-4.7) | -0.49% (-3.5) |
| 30+ points, men at 28 minutes or more: said before, says now, happened | 11.6%, 10.1%, 9.7% | 11.4%, 10.0%, 8.4% |

Assists of men at 32 minutes or more got worse in 2025-26 (+0.26%, z 2.1). Brier at DraftKings' close on 2026-27 didn't move (0.24994 to 0.24980, z -0.6).
Our own openers, 36 hours ahead, aimed at our own spread and total, every second game of 2025-26 (658) and all 491 of 2026-27:

| | Who plays known, 2025-26 | 2026-27 | Nobody known to sit, 2025-26 | 2026-27 |
|---|---|---|---|---|
| Points, rebounds, assists, CRPS | -0.36% (z -4.3) | -0.63% (-6.1) | -0.05% (-0.8) | +0.07% (0.4) |
| Points, CRPS | -0.45% (-6.4) | -0.60% (-6.5) | -0.34% (-5.5) | -0.11% (-0.9) |
| Brier at DraftKings' opening line | 0.2466 to 0.2460 on 43 games | 0.2476 both | 0.2505 to 0.2503 on 43 games | 0.2546 to 0.2551 (z 2.5) |

**A known fault.** With nobody known to sit, the gain is gone and the last cell got worse, because the spread curve was fitted knowing who sits: minutes now vary too little there (real misses 1.15 to 1.32 times the simulated ones, squared).
It comes from the narrower minutes, not from the first games or steals. A wider curve for games a day or more away is the next thing to test.

## Openers: the chance to play, and lines that keep up (31 December 2026)

**The chance to play (`nba/early.py`).** Before a team hands in its injury report, 7 to 9% of the men who look healthy end up sitting, and 16% of starters on the second night of a back-to-back. The openers gave them all 100%. They now get a
fairer chance, and the minutes they leave go to the bench and to men nobody expected (about 11 a team, carried as one player without a page), because that is what happens in real games. Lowering the chances alone made stars' averages too
high and was dropped. It stops as soon as the team's report is in, and doesn't apply in the playoffs. PRA CRPS, 36 hours ahead with nobody known to sit: −0.59% (z −4.6) on half of 2024-25, −0.65% (z −4.4) on half of 2025-26 (neither
used for choosing), −0.15% and −0.12% on 2026-27 (two seeds, not significant). Fitted by hand, scripts in the project's research folder.

**Lines that keep up (`openers/nba.py`, `knew`, `stale`).** Our lines were made once, 36 hours ahead, and again only when a regular was ruled out. In 29% of games a team plays again in between. They are now made again when a team
has finished a game or handed in its report, until a book has the game up. That isn't shown as news. The lines before it are kept in `versions` with `refreshed` until a book opens, in case it turns out to have been first.

**All of this day's changes together, against DraftKings' opening price.** 442 regular season games of 2026-27 to 25 December. The replay knows only the league's injury reports out at the time, so nothing about who sat later.
DraftKings opens a prop a median 16 hours before the tip, and its saved opening line is the one our own watcher saw in 92% of 1,884 props. "Mixed" is their price moved 0.331 of the way to ours; that share was fitted on part of these games.

| Lines made | Model | PRA CRPS, to the first row | Total to the close, average miss | Brier: theirs, mixed (z) | Edges of 2 points or more: bets, value at the close, return |
|---|---|---|---|---|---|
| 36 hours ahead, no report | new | – | 3.01 | 0.24702, 0.24656 (−1.7) | 3,687, −0.9%, +2.3% (z 0.9) |
| 24 hours | before | – | 2.92 | 0.24706, 0.24640 (−2.2) | 3,102, −0.7%, +5.7% (z 1.9) |
| 24 hours | new | – | 2.80 | 0.24706, 0.24628 (−3.1) | 2,991, −0.2%, +6.0% (z 2.2) |
| 18 hours | before | – | 2.87 | 0.24706, 0.24642 (−2.5) | 2,950, −0.1%, +5.0% (z 1.8) |
| 18 hours | new | −0.96% (z −3.5) | 2.68 | 0.24706, 0.24619 (−3.8) | 2,833, +0.6%, +7.0% (z 2.5) |

At 18 hours, new against before: points CRPS −0.70% (z −5.2), PRA −0.52% (z −3.3), no stat worse.

At 36 hours, knowing no report at all, narrower minutes alone had scored worse at DraftKings' opening price (z +2.5). All changes together are better there: Brier −0.0015 (z −4.2), points CRPS −1.11% (z −7.1),
PRA −0.95% (z −5.1), blocks +0.41% (z +1.0). The men expected are listed a little differently than in the first test.

**One bet a player.** Only his largest corrected edge, 2 points or more: +2.7% at the closing price (z 6.1) over 1,088 bets, above zero in both halves and all three months, +2.9% with a second seed. It was one of five checks written down before looking.
Then 39 games it had never seen (26 to 30 December): −0.0% on 67 bets, where all props together lost 4.1%. That missed the mark (above zero) and is too few to say more. So **a profit isn't shown**. The rule is followed on games from 1 January, unchanged,
and judged at 300 bets.

## Settled, or waiting on news (31 December 2026)

Each projection now says whether news is still due (`nba/export.py` `waiting`, fields in `sim/export/FORMAT.md`). The idea comes from the study of where DraftKings' closing price beats us. That study sorted props by who really sat, which nobody knows beforehand,
so the split was made again from what an 18-hour replay knew itself: 442 games of 2026-27, points, rebounds, assists and threes, squared miss over our average, DraftKings' closing line against ours.

| | Share of props | Share of the book's lead | Book's lead (z) | Odd days, even days |
|---|---|---|---|---|
| Waiting: team hasn't reported, he is in doubt, or a teammate of 15+ minutes is | 55% | 83% | 0.072 (4.8) | 0.090, 0.051 |
| Settled | 45% | 17% | 0.018 (1.9) | 0.025, 0.009 |
| Only: his team hasn't reported | 16% | 55% | 0.169 (3.9) | 0.230, 0.114 |

A second seed gives the same. So the book's lead is about four times as large while news is due, and small but not gone when nothing is. A settled projection isn't a bet: nothing here shows a profit.

**Narrower points and starters' rebounds.** Our spread is about 5% wider in variance than results for points and 6 to 11% for starters' rebounds. Pulling the finished distributions in by one factor each, fitted on 2025-26, changed the CRPS of 2026-27 by +0.002% for points (z 0.2) and −0.03% for starters' rebounds (z −2.0).
The mark asked for z −2 in both. Even in the season it was fitted on the gain is under 0.1%. **Not built.**

**Likely rest before a team reports (`nba/early.py`, now in `nba/live.py` too).** The openers already gave men on no injury list a fairer chance to play before their team's report. The live runs still gave them all 100%. A game a team plays the night before
now counts as well when it is still to come. Replay 18 hours ahead, aimed at the closing game lines, the teams that had not reported by then (135 games of 2026-27, 4,644 props), CRPS without any player line:

| | Change | z |
|---|---|---|
| All | −1.18% | −2.8 |
| Points | −1.34% | −2.6 |
| Rebounds | −0.76% | −1.5 |
| Assists | −1.20% | −2.7 |

Their opponents didn't change. Where DraftKings has a line the site moves our numbers most of the way to it, so there the gain is smaller. It stops when the team reports or its starters are named, and isn't used in the playoffs. The weights come from earlier seasons.
The site keeps showing the chance to play that a man's status gives. `inputs.who` in the record keeps that one too.

## Rested regulars before the playoffs (1 January 2027)

About half the playoff and play-in teams of 2021-22 to 2025-26 (51 of 100) rested at least half their regulars in one of their last five games. Our short memory of minutes counts the last two games most, so the bench looked like starters. For play-in and playoff games such a
night is now left out of the minutes and habits of that team's players (`REST`, `State.rested`, `postseason` in `nba/features.py`); it still counts for the teams. The regular season doesn't change. The rule and its mark (squared minutes miss better at z −2, same
sign in both halves of the seasons) were written before looking. Who was available was known, and games were aimed at the closing line.

| The 51 teams | Player games | Squared minutes miss | Points CRPS | Rebounds | Assists | Threes |
|---|---|---|---|---|---|---|
| First 3 games (each of the five seasons better in minutes and points) | 1,456 | −20.5% (z −9.2) | −3.1% (−5.1) | −3.2% (−6.3) | −2.1% (−3.8) | −1.9% (−3.6) |
| Games 4 to 7 | 1,538 | −5.6% (−3.1) | −0.8% (−1.5) | −0.5% (−1.2) | −0.5% (−1.1) | 0.0% |
| Later | 2,034 | −1.8% (−2.4) | 0.0% | 0.0% | +0.2% (0.6) | −0.2% (−1.1) |

The books know this too, so it closes a fault; it doesn't show an edge.

**The play-in** keeps the regular season's minutes formula: the playoff one was worse on its 30 games (squared miss 52.5 against 49.8, z 2.0). But hardly anyone is rested in it: 2.5% of men who played last time weren't available, against 7% in the regular season and 1.7% in the
playoffs. So the chance to play before the report (`nba/early.py`) is now left out there, as in the playoffs.

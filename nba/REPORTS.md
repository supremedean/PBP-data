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
(2.2 standard errors), on the two halves of 2025-26 +0.06% (0.5) and −0.13% (1.2), PRA the same, and the Brier score of assists at DraftKings' close on 2026-27 better by 0.0023 (3.9). About 1.5% of the gap is left. Steals are 6 to 7% too
high this season for another reason, and are left alone.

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

## Known gaps

- Steals are about 7% too high in 2026-27 (3% in 2025-26).
- Stars are still about 1 point low and heavy minutes about 2.7 minutes high (the few players simulated at 36 or more).
- Overtime comes up in 3.8% of games against about 4.7% in regulation ties. The endgame is too simple.
- Totals spread 18.9 points against a real 17.8.
- Quarter props are not exported.
- Games without a betting line are simulated from player rates alone and have not been tested.

## Commands

```
pip install -r sim/requirements.txt
python -m nba.ingest --seasons 2023 2027      # about 3 minutes the first time, seconds after
python -m nba.features && python -m nba.shape && python -m nba.fit
python -m nba.ingest --seasons 2022 2026 && python -m nba.fit_minutes          # the minutes trees
python -m nba.fit_rates          # the rate trees, after the minutes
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

**First basket** (`nba/first.py`). Every first basket but one since 2022-23 went to a starter. A starter's chance is his side's chance times his share of it. The side's chance comes from who jumps and the spread: the team that shoots first scores first 64% of the time. His share comes from his shots in the first four minutes, how often he made his team's first basket before, and how well he shoots. The simulated games only decide who starts, because their opening minutes look like any others.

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

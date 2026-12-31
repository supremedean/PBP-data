# Game script: do the simulator's links between results match real games?

The Game script page (script-page.js, script-core.js) shows how one result moves another inside a game. This is the check of those links, run on 2026-12-31 with the scripts kept in the project folder `game-script/validation/` (`sim_side.js`, `real_side.py`). Nothing was tuned from it. The page warns on the one link that failed (a quarterback's passing numbers with the margin) and on NBA points in a blowout, which one season can't settle. Run it again before removing a warning or after an engine change that touches play calling by score.


Lift = P(B | A) - P(B), in percentage points. "Over" = strictly above the player's own median; values at the median are dropped for that pair. "call" = DISAGREE if the gap is over 5 points, or the signs differ and the real value is more than 2 SE from zero. Nothing was tuned.

## Reading

- NFL links that are about right: quarterback with his receivers (classes 1-3), with his RB1 (4), receptions with yards (6), opposing quarterbacks (7), game total (14-16), and RB1 with winning (9, 11, 18). RB1 against the opposing RB1 (8) has the right sign but is 2.8 points weaker in the simulator (1.8 SE).
- NFL, the one disagreement: winning by 14+ with QB passing yards (12) is +7.6 in the simulator against +0.3 +/- 2.1 real, so the page should not show it. The smaller version, winning with QB passing yards (10), is also too strong (+3.3 against +0.3, 3.2 SE) though under the 5-point bar.
- NFL, close to the bar: losing by 14+ with QB pass attempts (13) is too weak (+0.6 against +5.5, gap 4.9), and QB passing TDs over with a WR1 touchdown (17) is somewhat too strong (+21.0 against +17.3, 3.6 SE).
- NBA: one disagreement by the rule, winning by 15+ with S1 points (9): +3.3 against -3.8 +/- 4.1, only 1.7 SE, so the real sample cannot settle it. S1 with the opposing S1 points (5, +1.6 against +6.2) and S1 with S2 points (1, -5.1 against -1.3) are within 5 points but may be too weak and too strongly negative; the real NBA sample is small (SE about 2 to 4), so "ok" there means "not shown to be wrong".
- No class has a wrong sign where the real value is more than 2 SE from zero.

## NFL (lift in percentage points)

| class (A x B) | real lift ± SE (n) | sim lift | sim - real (in SE) | P(B) real / sim | P(A) real / sim | sim per team-game: mean, sd, 10th..90th | call | sim lift, not conditioned on playing |
|---|---|---|---|---|---|---|---|---|
| 1 QB pass yds x WR1 rec yds | +15.2 ± 1.0 (n=2228) | +14.8 | -0.4 (-0.4) | 50.4% / 50.1% | 55.4% / 50.3% | +14.8, 2.1, +11.7..+17.2 | ok | +13.8 |
| 2 QB pass yds x WR2 rec yds | +10.8 ± 1.0 (n=2033) | +12.1 | +1.3 (+1.3) | 50.3% / 50.0% | 54.9% / 50.5% | +12.0, 2.1, +9.2..+14.5 | ok | +10.9 |
| 3 QB pass yds x TE1 rec yds | +9.6 ± 1.0 (n=2045) | +11.7 | +2.1 (+2.2) | 50.0% / 50.1% | 55.5% / 50.5% | +11.7, 2.3, +8.7..+15.0 | ok | +10.8 |
| 4 QB pass yds x RB1 rush yds | -4.1 ± 1.0 (n=2156) | -3.8 | +0.3 (+0.3) | 50.3% / 50.1% | 54.3% / 49.9% | -3.7, 1.9, -5.7..-1.5 | ok | -3.5 |
| 5 WR1 rec yds x WR2 rec yds | +0.1 ± 1.2 (n=1921) | -1.2 | -1.3 (-1.1) | 50.2% / 49.4% | 48.2% / 49.4% | -1.2, 1.3, -2.8..+0.4 | ok | -2.1 |
| 6 WR1 receptions x WR1 rec yds | +36.1 ± 1.2 (n=1907) | +35.3 | -0.9 (-0.8) | 49.9% / 50.2% | 49.4% / 50.3% | +35.5, 4.2, +29.8..+40.6 | ok | +36.7 |
| 7 QB pass yds x opp QB pass yds | +2.4 ± 1.3 (n=2362) | +2.5 | +0.1 (+0.0) | 54.7% / 50.0% | 54.7% / 50.0% | +2.5, 1.4, +0.6..+4.0 | ok | +2.4 |
| 8 RB1 rush yds x opp RB1 rush yds | -7.4 ± 1.6 (n=1956) | -4.6 | +2.8 (+1.8) | 50.2% / 50.0% | 50.2% / 50.0% | -4.6, 0.9, -5.7..-3.1 | ok | -4.1 |
| 9 team wins x RB1 rush yds | +12.2 ± 1.0 (n=2307) | +9.8 | -2.4 (-2.3) | 49.9% / 50.0% | 50.7% / 49.8% | +11.3, 4.5, +6.7..+17.4 | ok | +9.3 |
| 10 team wins x QB pass yds | +0.3 ± 0.9 (n=2539) | +3.3 | +3.0 (+3.2) | 54.5% / 50.0% | 50.0% / 50.0% | +4.4, 3.5, +1.4..+8.8 | ok | +3.4 |
| 11 wins by 14+ x RB1 rush yds | +17.3 ± 2.2 (n=2307) | +16.6 | -0.7 (-0.3) | 49.9% / 50.0% | 17.7% / 16.1% | +20.3, 6.4, +12.8..+27.9 | ok | +15.7 |
| 12 wins by 14+ x QB pass yds | +0.3 ± 2.1 (n=2539) | +7.6 | +7.2 (+3.4) | 54.5% / 50.0% | 17.3% / 16.2% | +9.2, 4.1, +5.4..+13.9 | DISAGREE (gap > 5) | +7.7 |
| 13 loses by 14+ x QB pass att | +5.5 ± 2.2 (n=2432) | +0.6 | -4.9 (-2.3) | 54.9% / 49.9% | 17.2% / 15.8% | +2.7, 4.9, -2.5..+9.9 | ok | -0.2 |
| 14 total over book x QB pass yds | +11.7 ± 1.0 (n=2517) | +12.9 | +1.2 (+1.2) | 54.6% / 50.0% | 48.4% / 49.2% | +12.9, 1.5, +11.4..+14.7 | ok | +12.5 |
| 15 total over book x WR1 rec yds | +6.5 ± 1.1 (n=2364) | +6.3 | -0.2 (-0.2) | 50.0% / 50.0% | 49.2% / 49.2% | +6.3, 1.1, +4.7..+7.6 | ok | +6.0 |
| 16 total over book x RB1 rush yds | +1.8 ± 1.0 (n=2289) | +2.7 | +0.9 (+0.9) | 49.9% / 50.0% | 49.3% / 49.0% | +2.7, 1.1, +1.5..+3.8 | ok | +2.4 |
| 17 QB pass TD over x WR1 scores | +17.3 ± 1.0 (n=1531) | +21.0 | +3.8 (+3.6) | 35.7% / 33.2% | 57.0% / 52.2% | +21.0, 6.0, +15.1..+29.2 | ok | +18.9 |
| 18 RB1 scores x team wins | +13.8 ± 1.1 (n=2425) | +12.1 | -1.8 (-1.6) | 50.6% / 49.8% | 44.0% / 45.9% | +9.7, 2.8, +5.8..+13.2 | ok | +12.2 |

## NBA (lift in percentage points)

| class (A x B) | real lift ± SE (n) | sim lift | sim - real (in SE) | P(B) real / sim | P(A) real / sim | sim per team-game: mean, sd, 10th..90th | call |
|---|---|---|---|---|---|---|---|
| 1 S1 pts x S2 pts | -1.3 ± 2.2 (n=545) | -5.1 | -3.8 (-1.8) | 47.9% / 49.4% | 48.4% / 50.2% | -5.1, 2.1, -7.3..-2.8 | ok |
| 2 S1 pts x team wins | +6.7 ± 1.7 (n=778) | +4.7 | -1.9 (-1.1) | 50.6% / 50.1% | 50.0% / 50.3% | +4.9, 1.5, +2.4..+6.6 | ok |
| 3 S1 ast x S2 pts | +6.3 ± 2.1 (n=470) | +3.7 | -2.6 (-1.2) | 48.9% / 49.6% | 50.4% / 50.3% | +3.7, 1.6, +1.2..+5.5 | ok |
| 4 A1 ast x S1 pts | +2.6 ± 3.2 (n=255) | +3.8 | +1.2 (+0.4) | 49.0% / 50.2% | 48.6% / 51.3% | +3.8, 1.4, +2.4..+5.1 | ok |
| 5 S1 pts x opp S1 pts | +6.2 ± 2.8 (n=616) | +1.6 | -4.6 (-1.6) | 49.8% / 50.3% | 49.8% / 50.3% | +1.6, 0.6, +0.5..+2.3 | ok |
| 6med S1 pts x total over (median) | +7.3 ± 1.9 (n=756) | +7.2 | -0.0 (-0.0) | 51.6% / 50.1% | 50.1% / 50.2% | +7.2, 1.0, +6.3..+8.4 | ok |
| 6book S1 pts x total over (book) | +6.3 ± 1.9 (n=778) | +7.0 | +0.7 (+0.4) | 47.7% / 48.9% | 50.0% / 50.3% | +7.0, 1.0, +5.9..+8.1 | ok |
| 7 R1 reb x team wins | +2.9 ± 1.9 (n=722) | +3.9 | +1.0 (+0.5) | 50.8% / 50.2% | 50.3% / 49.7% | +4.0, 1.4, +2.5..+6.2 | ok |
| 8 S1 pts x S1 ast | +3.0 ± 2.1 (n=610) | +2.1 | -0.8 (-0.4) | 50.3% / 50.2% | 49.5% / 50.2% | +2.2, 1.3, +0.5..+3.9 | ok |
| 9 wins by 15+ x S1 pts | -3.8 ± 4.1 (n=778) | +3.3 | +7.1 (+1.7) | 50.0% / 50.3% | 15.3% / 17.2% | +6.8, 6.1, +1.0..+15.6 | DISAGREE (gap > 5) |
| 10med S2 pts x total over (median) | +6.8 ± 1.9 (n=664) | +6.4 | -0.3 (-0.2) | 53.2% / 50.2% | 50.0% / 49.5% | +6.4, 1.1, +4.8..+7.8 | ok |
| 10book S2 pts x total over (book) | +7.0 ± 1.9 (n=683) | +6.3 | -0.7 (-0.4) | 49.2% / 48.9% | 49.8% / 49.4% | +6.3, 1.1, +4.7..+7.6 | ok |

## Assumptions and limits

Samples
- Simulator: 4,000 games per file, fixed seeds. NFL: 31 files (2026 weeks 16 and 17). NBA: 14 files. It only speaks for those matchups.
- NFL real: nflverse stats_player_week 2021-2025 and nfldata games.csv, regular season, 1,359 games. spread_line is not used in any class.
- NBA real: this season to date only, 487 final games (2026-10-20 on) from data/schedule.js joined to data/history teamLines. Player points summed to the final score in all 487. 30 teams.
- The brief said there were no book totals for real NBA games. data/schedule.js does have them (DraftKings over/under), so both versions are shown: "median" (as specified; real median total 224) and "book".

Method
- SE: bootstrap over games (4,000 resamples), medians and roles held fixed. n = team-games kept for the pair. SE does not include the simulator's own error (Monte Carlo noise is negligible; which 31 or 14 matchups were used is not covered).
- The sim lift in the main column pools counts over all team-games, as the real number does, so both include the effect of mixing stronger and weaker teams. The "per team-game" column is the lift inside one matchup, which is what a page about one game would show. It differs most for classes 9-13 (NFL) and 9 (NBA). Those per-matchup values for rare events (win or lose by 14+) rest on fewer simulated games and spread widely.
- Simulator players are counted only in simulated games where they qualified (QB an attempt, RB a carry, WR/TE a target; NBA seconds > 0), matching the real side. The last NFL column shows the lift without that condition; no conclusion changes materially.
- Roles: real roles are season leaders, chosen with hindsight; simulator roles come from each file's simulated averages. NFL real QB = most attempts in that game.
- Real medians are season-long, so real lifts also carry differences between a player's games (opponent, injuries, role changes, weather). The simulator holds one matchup fixed. This is not corrected for.
- Real QB base rates are about 54.6%, not 50%, because a quarterback's median includes relief games that the "most attempts" rule leaves out. Rerun with QB medians from games with 10+ attempts (base rate about 51.7%): class 10 real +1.0 (gap +2.3), 12 real +1.3 (gap +6.3, still a disagreement), 13 real +4.3 (gap -3.7), 17 real +18.5 (gap +2.5).
- Class 17 drops games where QB passing TDs equal the median, which is many of them (n=1,531).
- Ties are not wins. A total equal to the line or median is dropped. TD = rushing plus receiving touchdowns. NBA class 4 is skipped when the assist leader is the top scorer.

## Rerun
    node sim_side.js sim_counts.json
    python3 -I real_side.py <dir with stats_player_week_2021..2025.parquet and games.csv> sim_counts.json <out dir>

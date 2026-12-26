# Matchup feature registry

One row per idea, so nobody tests the same thing twice. "In use" means a simulator or page reads it. Only the two "base of the lists" rows are in use, on the Matchups page. No projection reads `matchups/`.
Seasons are NFL years, or the year an NBA season ends. Numbers and marks: `REPORTS.md`.

## NFL

| Feature | Source | Known before the game? | Status |
|---|---|---|---|
| Team strength, pass lean, sacks, throw depth, completions, yards after catch, run yards by opponent | nflverse plays | Yes | In the simulator (`sim/models/teams.py`) |
| Missing linemen and defenders | Snaps, injuries | Yes | Two effects in the simulator (`sim/models/absent.py`) |
| Team style against team style, 2,592 pairs | FTN, PFR, participation | Yes | Tested 2026-12-25, no gain |
| Defense by position and throw depth | nflverse plays | Yes | Tested 2026-12-25, no gain |
| Targets by man or zone, one or two high safeties, blitz, pressure, player by player | Participation 2018-25 | Coverage: last season's only | Tested 2026-12-26. Real habit, too small to move a projection |
| Yards per target by the same | Participation | As above | Tested 2026-12-26, no gain |
| Quarterback yards by coverage, blitz, pressure | Participation | As above | Tested 2026-12-26, no gain |
| Running back yards by box count | Participation, FTN | Yes | Tested 2026-12-26, no gain |
| Quarterback scrambles by coverage | Participation from 2023 | Last season's only | Too few seasons to judge |
| Real opponent against an average one, whole effect | Simulator replay | Yes | Measured 2026-12-26. Holds for rushing yards, carries, completions, attempts, targets, interceptions. Not shown for passing yards, receptions, receiving yards, passing touchdowns. Base of the lists |
| Slot or outside, press, fronts, cornerback on receiver | None found | No | Not available |

## NBA

| Feature | Source | Known before the game? | Status |
|---|---|---|---|
| Opponent's turnovers, free throws, threes, assists, offensive rebounds | Box scores | Yes | In the simulator (`nba/players.py`) |
| Opponent's points allowed | Box scores | Yes | Strong on its own, already in the betting line |
| Opponent by position | Box scores | Yes | Tested 2026-12-26, no gain |
| Rim, middle, three and free throw diet against what a team allows there | Play-by-play | Yes | Tested 2026-12-26. Right direction, too small to pass. Lead |
| Pull-up and fast break diet | Play-by-play | Yes | Tested 2026-12-26, no gain |
| Corner or above-the-break threes | Play-by-play | Yes | Tested 2026-12-26, no gain |
| Blocks and rebounds allowed | Box scores | Yes | Lead, needs a replay on real closing lines |
| Usual shot blocker out | Box scores | Yes | Clear at the rim, already in the betting line |
| What the defense allows on an average-opponent projection | Box scores | Yes | Measured 2026-12-26. Holds for points, rebounds, assists, threes, blocks and PRA. Base of the lists, not a projection change |
| Drop, switch, trap, zone, open shots, defender assignments | NBA.com or paid | | Not allowed or not bought |

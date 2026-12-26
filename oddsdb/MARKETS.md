# Market registry

Written by `python -m oddsdb.registry`. Edit `oddsdb/registry.py`, not this file.

| Our key | Name on the site | For | The Odds API |
|---|---|---|---|
| `PASSY` | Pass Yards | player | `player_pass_yds` |
| `CMP` | Completions | player | `player_pass_completions` |
| `ATT` | Pass Attempts | player | `player_pass_attempts` |
| `PASSTD` | Pass TDs | player | `player_pass_tds` |
| `INT` | Interceptions | player | `player_pass_interceptions` |
| `RUSHY` | Rush Yards | player | `player_rush_yds` |
| `RUSH` | Rush Attempts | player | `player_rush_attempts` |
| `LONGRUSH` | Longest Rush | player | `player_rush_longest` |
| `RUSHTD` | Rush TDs | player | `player_rush_tds` |
| `RECY` | Receiving Yards | player | `player_reception_yds` |
| `REC` | Receptions | player | `player_receptions` |
| `LONGREC` | Longest Reception | player | `player_reception_longest` |
| `RECTD` | Receiving TDs | player | `player_reception_tds` |
| `TD` | Anytime TD | player | `player_anytime_td` |
| `FGM` | FG Made | player | `player_field_goals` |
| `KPTS` | Kicking Points | player | `player_kicking_points` |
| `PTS` | Points | player | `player_points` |
| `REB` | Rebounds | player | `player_rebounds` |
| `AST` | Assists | player | `player_assists` |
| `3PM` | Threes | player | `player_threes` |
| `PRA` | Pts + Reb + Ast | player | `player_points_rebounds_assists` |
| `P+R` | Pts + Reb | player | `player_points_rebounds` |
| `P+A` | Pts + Ast | player | `player_points_assists` |
| `R+A` | Reb + Ast | player | `player_rebounds_assists` |
| `STL` | Steals | player | `player_steals` |
| `BLK` | Blocks | player | `player_blocks` |
| `S+B` | Steals + Blocks | player | `player_blocks_steals` |
| `TOV` | Turnovers | player | `player_turnovers` |
| `ML` | Moneyline | game | `h2h` |
| `SPREAD` | Spread | game | `spreads` |
| `TOTAL` | Total | game | `totals` |
| `FIRST_TD` | First TD Scorer | player | `player_1st_td` |
| `FIRST_BASKET` | First Basket | player | `player_first_basket` |
| `DOUBLE_DOUBLE` | Double-Double | player | `player_double_double` |
| `LONGPASS` | Longest Completion | player | `player_pass_longest_completion` |
| `PASSRUSHY` | Pass + Rush Yards | player | `player_pass_rush_yds` |
| `RUSHRECY` | Rush + Rec Yards | player | `player_rush_reception_yds` |
| `PRRY` | Pass + Rush + Rec Yards | player | `player_pass_rush_reception_yds` |
| `PRRTD` | Pass + Rush + Rec TDs | player | `player_pass_rush_reception_tds` |
| `RRTD` | Rush + Rec TDs | player | `player_rush_reception_tds` |
| `XPM` | PAT Made | player | `player_pats` |
| `SACK` | Sacks | player | `player_sacks` |
| `TACKLE` | Solo Tackles | player | `player_solo_tackles` |
| `TA` | Tackles + Assists | player | `player_tackles_assists` |
| `DEFINT` | Interceptions Made | player | `player_defensive_interceptions` |
| `LAST_TD` | Last TD Scorer | player | `player_last_td` |
| `TRIPLE_DOUBLE` | Triple-Double | player | `player_triple_double` |
| `FIRST_TEAM_BASKET` | Team First Basket | player | `player_first_team_basket` |
| `FGMADE` | Field Goals Made | player | `player_field_goals` |
| `FTM` | Free Throws Made | player | `player_frees_made` |
| `FTA` | Free Throws Attempted | player | `player_frees_attempts` |
| `TEAM_TOTAL` | Team Total | team | `team_totals` |
| `ML3` | Moneyline (3-way) | game | not offered |

Alternates end in `_alternate` (players) or start with `alternate_` (games). `_h1`, `_h2` and `_q1` to `_q4` are halves and quarters.
Books: `draftkings` is DraftKings, `fanduel` is FanDuel, `betmgm` is BetMGM, `williamhill_us` is Caesars, `pinnacle` is Pinnacle, `fanatics` is Fanatics.

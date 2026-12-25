# How the parts fit together

## Python pieces

| Piece | File | Gives |
|---|---|---|
| Labels | `firsttd/labels.py` | `data/firsttd/labels/<season>.csv` |
| Store | `firsttd/store.py` | point-in-time tables, read only through `store.load().view(at)` |
| Team model | `firsttd/team.py` | `TeamModel().fit(view).predict(view, games)` |
| Player usage and shares | `sim/features/scoring.py` | `Usage(view).team(game_id, team)`; shared with the simulator |
| Market | `firsttd/market.py`, `firsttd/rules.json` | de-vig, fair odds, expected value, settlement rules |
| Simulator link | `firsttd/simlink.py` | first touchdown from a sim's play log, and the reconciliation test |
| Joining and export | `firsttd/joint.py`, `firsttd/export.py` | game files |
| Backtest and grading | `firsttd/backtest.py`, `firsttd/grade.py` | `data/firsttd/record.json` |

`team.predict` returns one dict per game:

    {"game_id", "game": [7 probabilities in team.OUTCOMES order, sum 1],
     "team": {"home": [rush, pass, return, none], "away": [...]},     each sums to 1: how that club's own first touchdown comes
     "opening": {"home": p, "away": p},   P(that side gets the opening kickoff and scores an offensive touchdown on that drive)
     "drives": [{"n": 1, "p": p}, ...],   P(the game's first touchdown comes on drive n), first 6
     "q1": p, "receives": P(home receives)}

`Usage.team` returns one dict per player, plus one with gsis_id None and name "Other players":

    {"gsis_id", "name", "pos", "p_active", "snaps": [mean, low, high],
     "rush": share of the club's early rushing touchdowns, "pass": same for receiving touchdowns,
     "rush_full", "pass_full": shares over the whole game, "return": share of the club's return and defensive touchdowns,
     "usage": {...recent per-game numbers for the page...}, "reasons": [short strings]}

Each share column sums to 1 over the list. Shares are averaged over who is active, so an uncertain player has a smaller one.
`Usage.team_touchdowns(game_id, team, team_total)` gives the expected number of rushing and passing touchdowns.

## Files the page reads

`data/firsttd/index.json`

    {"updated": ISO, "season": 2026, "weeks": [{"week": 17, "dir": "2026-wk17", "games": ["2026_17_DAL_NYG", ...]}], "current": "2026-wk17"}

`data/firsttd/<season>-wk<week>/<game_id>.json` (under 100 KB)

    {"meta": {"game_id", "espn", "week", "season", "kickoff": ISO UTC, "as_of": ISO UTC, "seed", "source": "drive model"|"simulator", "inactives_known": bool,
              "home": {"abbr", "name"}, "away": {"abbr", "name"},   ESPN abbreviations, as in data/schedule.js
              "spread": home expected margin, "total", "versions": {...}, "rules": {book: one-line summary}, "flags": [strings to show as warnings]},
     "team": {"home_offense", "away_offense", "home_dst", "away_dst", "none": sum to 1,
              "split": {"home": {"rush", "pass"}, "away": {...}}, "receives": {"home", "away"}, "opening_td": {"home", "away"}, "drives": [{"n","p"}], "q1",
              "first_for_team": {"home": P(club scores a touchdown), "away"}},
     "players": [{"id": gsis, "espn", "name", "team": "home"|"away", "pos", "game_first", "team_first", "anytime",
                  "fair": {"game_first": american, "team_first", "anytime"},
                  "books": {book: {"game_first": {"price": american, "novig": p, "edge": p, "ev": per $1, "at": ISO}, "anytime": {...}}},   {} when no prices are available
                  "snaps": [mean, low, high] as shares 0 to 1, "p_active", "rush_share", "pass_share", "goal_line_share",
                  "recent": [{"game": id, "week", "opp", "snaps": share, "snap_n", "carries", "targets", "rz_carries", "rz_targets", "goal_touches", "tds", "partial": bool}] newest last, up to 8,
                  "reasons": [strings]}],
     "other": {"home": {"game_first", "team_first"}, "away": {...}},       unlisted players
     "history": {"home": [{"game_id", "espn", "season", "week", "opp", "date", "unit": "offense"|"defense"|"special"|"none", "kind", "scorer", "qtr", "clock", "wall": ISO or null, "yards": int or null, "game_first": bool}] newest first, up to 10, "away": [...]}}

`data/firsttd/record.json`

    {"updated", "backtest": {"seasons": [2021, ...], "games", "metrics": [{"name", "model", "baseline", "baseline_name", "note"}],
                "calibration": {"game_first": [{"bucket", "n", "predicted", "actual", "low", "high"}], "team_first": [...], "anytime": [...]},
                "market": null or {"games", "log_loss_model", "log_loss_market", "roi", "roi_low", "roi_high", "bets"}, "notes": [strings]},
     "live": {"games", "log_loss_model", "log_loss_baseline", "top3", "calibration": [...], "weeks": [{"week", "games", "top3_hits", "log_loss"}]}}

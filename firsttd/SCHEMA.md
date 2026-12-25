# How the parts fit together

## Python pieces

| Piece | File | Gives |
|---|---|---|
| Labels | `firsttd/labels.py` | `data/firsttd/labels/<season>.csv` |
| Store | `firsttd/store.py` | point-in-time tables, read only through `store.load().view(at)` |
| Team model | `firsttd/team.py` | `TeamModel().fit(view).predict(view, games)` |
| Player usage and shares | `sim/features/scoring.py` | `Usage(view).team(game_id, team)`; shared with the simulator |
| Market | `firsttd/market.py`, `firsttd/rules.json` | de-vig, fair odds, expected value, settlement rules |
| Market blend | `firsttd/blend.py`, `firsttd/params/blend.json` | board checks, average over books, and the final numbers where prices exist |
| Price history import | `firsttd/oddspapi.py` | saved OddsPapi replies to the price format of `firsttd/odds.py`, in `firsttd/cache/oddspapi` |
| Final test | `firsttd/holdout.py`, `firsttd/params/frozen.json` | `data/firsttd/holdout-2026.json`, once |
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

## The simulator's file

The drive model is in charge until the simulator writes `sim/params/backtest.json` with `{"passed": true}` (`simlink.ready()`). From then on the
export shows the simulator's numbers for every game with a usable file. Whether or not it is in charge, a usable file is always compared with
the drive model (`simlink.reconcile`) and differences go to `meta.flags`.

`data/sim/firsttd/<season>-wk<week>/<game_id>.json`, written by the simulator with `simlink.publish(game, simlink.results(log, sims), as_of, inactives_known)`

    {"game_id", "as_of": ISO UTC, "inactives_known": bool, "sims", "source": "simulator",
     "game": [7], "error": [7 standard errors], "team", "opening", "drives", "q1", "receives",      as in team.predict
     "players": {gsis_id: [game_first, team_first, anytime]},                 not conditional on being active; kick returns count for a listed returner
     "other": {"home": [game_first, team_first, anytime], "away": [...]},     offensive touchdowns by anyone without an ID
     "dst": {"home": game_first, "away": game_first}}                         returns and defensive touchdowns by anyone without an ID

`results` needs a `scorer` column of gsis IDs in the play log, empty where nobody is named. Without it `players` is `{}` and the export splits
the simulator's club numbers with the shared usage in `sim/features/scoring.py`.

A file is used if it was made at or before the export's own time, before kickoff and within 24 hours, and if it knows the inactives whenever the
export does. Every player must come from `Usage.team` for that game. Sums and order are checked as for the drive model; a file that fails is
left out, the drive model is shown, and `meta.flags` says why.

## Seasons

`firsttd/seasons.py` picks the season (a new one starts on August 1) and saves an empty stand-in for each nflverse file that is not out yet.
The daily run rests when `data/schedule.js` has no game within 7 days back or 9 days ahead.

## Files the page reads

`data/firsttd/index.json`

    {"updated": ISO, "season": 2026, "weeks": [{"week": 17, "dir": "2026-wk17", "games": ["2026_17_DAL_NYG", ...]}], "current": "2026-wk17"}

`data/firsttd/<season>-wk<week>/<game_id>.json` (under 100 KB)

    {"meta": {"game_id", "espn", "week", "season", "kickoff": ISO UTC, "as_of": ISO UTC, "seed", "source": "drive model"|"simulator", "inactives_known": bool,
              "monte_carlo": null for the drive model, which is exact, or {"sims", "as_of": ISO, "error": [7 standard errors in team.OUTCOMES order], "top_player_error": standard error of the favorite's game_first},
              "home": {"abbr", "name"}, "away": {"abbr", "name"},   ESPN abbreviations, as in data/schedule.js
              "spread": home expected margin, "total", "versions": {...}, "rules": {book: one-line summary}, "flags": [strings to show as warnings],
              "market": {"books": [books whose prices were used], "model_weight": weight on the model, 1 without prices}, "edges_shown": bool},
     "team": {"home_offense", "away_offense", "home_dst", "away_dst", "none": sum to 1,
              "split": {"home": {"rush", "pass"}, "away": {...}}, "receives": {"home", "away"}, "opening_td": {"home", "away"}, "drives": [{"n","p"}], "q1",
              "first_for_team": {"home": P(club scores a touchdown), "away"}},
     "players": [{"id": gsis, "espn", "name", "team": "home"|"away", "pos", "game_first", "team_first", "anytime",
                  "model_first": the model's own game_first before the market blend,
                  "fair": {"game_first": american, "team_first", "anytime"},
                  "books": {book: {"game_first": {"price": american, "novig": p, "edge": p, "ev": per $1, "at": ISO}, "anytime": {...}}},   {} when no prices are available
                  "snaps": [mean, low, high] as shares 0 to 1, "p_active", "rush_share", "pass_share", "goal_line_share",
                  "recent": [{"game": id, "week", "opp", "snaps": share, "snap_n", "carries", "targets", "rz_carries", "rz_targets", "goal_touches", "tds", "partial": bool}] newest last, up to 8,
                  "reasons": [strings]}],
     "other": {"home": {"game_first", "team_first"}, "away": {...}},       unlisted players
     "history": {"home": [{"game_id", "espn", "season", "week", "opp", "date", "unit": "offense"|"defense"|"special"|"none", "kind", "scorer", "qtr", "clock", "wall": ISO or null, "yards": int or null, "game_first": bool}] newest first, up to 10, "away": [...]}}

A game file is rewritten only when something other than `as_of` and `versions` changed, or when it is 12 hours old. `index.json` is written when a game file was.
A full slate adds about 105 KB to the repository each time it changes.

`data/firsttd/record.json`

    {"updated", "backtest": {"seasons": [2021, ...], "games", "metrics": [{"name", "model", "baseline", "baseline_name", "note"}],
                "calibration": {"game_first": [{"bucket", "n", "predicted", "actual", "low", "high"}], "team_first": [...], "anytime": [...]},
                "market": null or {"games", "log_loss_model", "log_loss_market", "roi", "roi_low", "roi_high" (null without bets), "bets", "void", "thresholds": {season: edge}, "clv", "clv_low", "clv_high", "clv_bets", "beat_close" (only when closing prices exist), "difference": [mean, low, high], "blend_weight"},
                "ladder" and "ladder_2026": [{"name", "log_loss", "lead": [mean, low, high], "anytime_brier", "anytime_lead": [mean, low, high], "top3"}]   simpler versions, and the model's lead over each; negative is better,
                "notes": [strings]},
     "live": {"games", "log_loss_model", "log_loss_baseline", "top3", "calibration": [...], "weeks": [{"week", "games", "top3_hits", "log_loss"}]}}

`edge` and `ev` are left out of every price while `edges_shown` in `firsttd/params/blend.json` is false. The page hides edges too, typed prices included, unless a
file's `meta.edges_shown` is true.

`metrics_2026`, `calibration_2026` and `ladder_2026` in `record.json` stay empty: 2026 is scored only by `firsttd/holdout.py`.

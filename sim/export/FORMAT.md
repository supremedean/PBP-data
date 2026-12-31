# Simulator output format, version 1

These files, all plain JSON with UTC times (`2026-12-25T18:00:00Z`):

| File | Contents | Loaded |
|---|---|---|
| `data/sim/index.json` | One short row per game | When the tab opens |
| `data/sim/lists/<season>-wk<week>.json`, `data/sim-nba/lists/<Eastern day>.json` | The same rows for games that left `index.json`, a few days after they ended. `past` in `index.json` names each list and its games | When an older week or day opens |
| `data/sim/<season>-wk<week>/<game_id>.json` | Distributions, factors | When a game opens |
| `data/sim/<season>-wk<week>/<game_id>-replay.json` | 200 stored sims, every play | When the replay opens |
| `data/sim/<season>-wk<week>/engine.json` | The league tables for playing a game again | When a visitor runs a game |
| `<game file>.updates.json` (without its `.json`) | The projection before and after a player's availability changed, see `news/CONTRACT.md`. `updates` in the index row names it | With News & Updates |
| `data/sim/record.json` | Track record | When that page opens |
| `data/sim/edges.json` | How past bets with an expected gain did | When an upcoming game's page opens |
| `data/sim/plays.json`, `data/sim-nba/plays.json` | How the Best plays tab's rules did this season. Made by hand with `python -m sim.backtest.plays` and `python -m nba.plays` | When that tab opens |
| `data/sim/reports/index.json`, `data/sim/reports/<game_id>.json` (and in `data/sim-nba`) | What happened next to what we said, see `reports/README.md` | When a finished game opens |

`game_id` is the nflverse ID. `meta.espn` joins it to the site's schedule. Each file must stay under 300 KB.
A reader refuses a `schema` it does not know. New optional fields do not change the number; renamed or removed ones do.
`meta.versions` holds `format`, `store` (when the data store was built), `sources` (date of the newest file behind each table), and `inputs` and `params`,
fingerprints of all source file dates and of the saved parameters. Two runs with the same versions, `as_of`, seed and code should match.
`"sample": true` marks made-up data, and the page puts a banner over it.

Saved picks and their results are in `data/picks/`, described in `picks/README.md`.

## What the engine hands over

`sim.export.game.build(...)` takes the engine's play log (`Game.play()`) plus:

- **Two player columns in the log**, slot numbers in the offense's own list, or -1: `passer` (passes, spikes and sacks) and `player`
  (the intended receiver on passes, the ball carrier on runs, scrambles and kneels). Each side has one kicker, so kicks need no column.
  `sim.export.stats.attach(log, slots, kickers)` turns slots into places in the players list. Every player stat is counted from these,
  so box scores add up to the team by construction.
- **`snaps`**, an array of players by sims: offensive snaps played. Optional.
- **`players`**, a list of `{id, name, team: "home"|"away", pos, snap_share: {recent, projected}, reasons: [..], status}`. `id` is the `gsis_id`.
- **`stages`**, for the Why panel: `[(label, note, log, sims), ...]`, cumulative runs with the same seed, starting from two average teams at a neutral site.
  The last one is the projection itself. Fewer sims are fine for the earlier ones.
  `steps`, `[(label, note, home points, away points), ...]`, is a shorter form that explains the margin and total but not single players.

`python -m sim.export 2026_17_BUF_NE` does all of this for a real game from `sim.project` and writes both files.

## Distributions

Every distribution has the same shape:

```
{"mean": 61.2, "q": [18, 36, 57, 82, 109], "from": 0, "n": [412, 3, 0, 9, ...]}
```

- `q` holds the 10th, 25th, 50th, 75th and 90th percentiles.
- `n[i]` is how many sims landed exactly on `from + i`. Counts add up to `meta.sims`, or for a player to the sims where they took a snap, since a bet on someone who doesn't play is void. The page works out any line, bin or percentile from them.
- If a calibration layer ships, it changes these counts, so the chart and P(over) can never disagree. Counts may then be decimals.

A distribution with a market line also has `line`:

```
"line": {"value": 58.5, "open": 55.5, "at": "2026-12-25T03:05:09Z", "book": "DraftKings", "over": 0.487, "push": 0, "price": null}
"alts": [[49.5, 0.581, 0], ...]          // line, P(over), P(push)
```

`price` is `[over, under]` in American odds when a source has it. For the NFL it comes from The Odds API (`sim/prices.py`) and only when it is for this exact line. `meta.prices_at` says when it was read. Otherwise it is null and the page shows fair odds alone.

## Game file

| Key | Contents |
|---|---|
| `schema`, `sample` | 1, and true for made-up data |
| `meta` | `game`, `espn`, `season`, `week`, `kickoff`, `as_of`, `sims`, `seed`, `versions`, `neutral`, `venue`, `roof`, `home` and `away` (`abbr`, `name`, `color`), `market` (`home_by`, `total`, `at`, `book`), `weather` (`at` is when that forecast was made, which can be before this run if the weather service did not answer), `trust` (the correction toward the book: `lift` and `trust`, and in `priced` the pair for catches, passing touchdowns and interceptions; null when it was not applied), `out` (`name`, `team`, `pos`, `status`), `unused` (inputs shown but not used in the projection), optional `inactives` (`at`, `home` and `away` lists of names) |
| `win` | `home`, `away`, `tie`, adding to 1, and `overtime` |
| `margin`, `total` | Distributions, home minus away for margin. `line.over` on margin means the home team covers |
| `score` | `home` and `away` distributions |
| `joint` | `{"step": 4, "n": [[..]]}`: rows are home score bands, columns away. The last band is open-ended |
| `periods` | `{"Q1": {"home": dist, "away": dist}, ...}` for Q1 to Q4, H1 and H2 |
| `first_td` | `other` (defense or return) and `none`; each player has a `first_td` |
| `team` | `home` and `away`, each `{stat: dist}` |
| `players` | Below |
| `scenarios` | Optional. What a regular in doubt does to his teammates if he plays or sits, see `news/CONTRACT.md` |
| `factors` | `margin`, `total` and `players[id][stat]`, each `[start, change, change, ...]` in the order of `labels`. Optional `from`: the step that player lists start at, because the first steps have no players in them |
| `setup` | Optional. What a visitor's browser needs to play this game again, see "Playing a game again" |

`home_by` is points the home team is favored by, as in nflverse.

**Who's out** (`absent`, NFL only, optional): `home` and `away`, each `{games, named, players, long, others}`. `named` is false until the club has said who is out. `players` are the regulars who are out:
`{id, name, pos, group, status, injury, usual, missed, last_week, with, without, neither, other_qb, work}`. `usual` is his share of his side's snaps, `missed` the games in a row he has missed so far. `with` and `without` are the club's games this season with and without him,
`{games, record: [won, lost, tied], points, allowed, yards_per_play, pass_share}`; yards are the opponent's for a defender, and `without` is null when there are none. `neither` counts games he only played a small part of, and `other_qb` the games without him that had another starting quarterback.
`work` is `{stat: "targets"|"carries", own, moved: [{id, name, with, with_games, without, without_games}]}`, per game. `long` holds regulars with fewer than two games for the club this season, `others` names of the rest. The model reads none of this.

**What's at stake** (`stakes`, NFL only, last two weeks of the regular season, else null; `sim/stakes.py`): `week`, `last`, `open` (earlier games not finished), `early` (made for the last week before the week before is over) and `past` (what teams in each place did). `home` and `away` are each `{record, half, division, can, win_can, lose_can, now, win, lose, group, settled}`: `can` lists the seeds still possible (0 is out), after a win and after a loss too; `now`, `win` and `lose` hold chances (`playoffs`, `division`, `bye`, `first_pick`), the middle `seed` and the average `pick`; `group` (last week only) is `locked`, `minor`, `open` or `out`; `settled` (only when `early`) is the chance that the seed is settled before the game.

**How they play** (`profile`, NFL only, optional, from three finished games on): `teams` is how many were ranked, `lately` how many games "recent" covers. `home` and `away` are each `{games, offense, defense, ball, starts}`.
`offense` and `defense` map a stat to `[value, place, league average]`, place 1 being the highest value. They are plain season numbers, not adjusted for opponents. `ball.targets` and `ball.carries` list
`{id, name, pos, out, games, share, recent}`: `out` if he is ruled out, doubtful or on a reserve list, his share of the team's total in the games he played this season, and in the team's last `lately` games (null if he played in none). `starts` counts games per starting quarterback. The model reads none of this. `play_action` and `blitz` come from FTN Data via nflverse (CC BY-SA 4.0) and need that credit.

**Team stats:** `PLAYS ATT CMP PASSY RUSH RUSHY SACK TO FD`. `PASSY` is before sack yards, so it equals the receivers' total.

**Player:** `{id, name, team, pos, snap_share, reasons, status, season, p_play, first_td, stats: {stat: dist}}`. `p_play` is the share of sims in which they play. `season` is `{games, stat: average}` over the games he has played this season, or null.

**Player stats:** the site's keys, `PASSY CMP ATT PASSTD RUSHY RUSH RECY REC`, plus `INT RUSHTD RECTD TGT LONGREC LONGRUSH TD FGM KPTS SNAPS`.
`TD` counts rushing and receiving touchdowns, so P(anytime) is 1 minus the share at zero. Scrambles and kneels count as carries, as the NFL counts them.
When `meta.trust` is set, every player stat with a line has been corrected toward that line (`sim/calibrate/trust.py`): counts, range, average, `line.over` and `alts` alike. Catches, passing touchdowns and interceptions with both prices known (`line.price`) are pulled toward the fair chance in them, by `meta.trust.price`; every other line is pulled toward even.
`RUSHY` of a starting quarterback is his simulated rushing yards times a factor from his usual ones, and a tight end's `LONGREC` times 0.92 (`sim/calibrate/misses.py`), before any line. Everything else, the replay included, stays as simulated, so those two can be a little higher there.
`line.raw` is the simulator's own P(over) before that, with pushes left out. Weekly grading refits the correction on it. `line.own` is `{mean, q}` before the correction, which the Best plays tab uses. Corrected stats no longer add up to the team exactly.
A player's list in `factors` then ends with one more step for the correction, which the margin and total don't have.
A stat a player almost never records (mean under 0.02) is left out.

## Replay file

`{"schema", "sample", "game", "as_of", "seed", "of": 10000, "players": [id, ..], "names": [[name, "home"|"away"], ..], "codes": [[side, kind, result, scored, try_points], ..], "featured": {"typical": 17, ...}, "sims": [..]}`

`of` is how many sims the stored ones were picked from. The file may be older than the game file, because runs close to kickoff only rewrite the game file.
So it carries its own names and times, and the page shows those. An index row with `"replay": null` has no replay yet.

One sim is `{"home": 27, "away": 20, "periods": [41, 44, 38, 45], "pass": [[0, player], ..], k, c, y, g, d, a, w}`. The one-letter fields are strings with one character per play:

| Field | Value |
|---|---|
| `k` | Index into `codes` |
| `c` | Seconds the play took off the clock |
| `y` | Yards to the end zone before the snap |
| `g` | Yards gained, plus 50 |
| `d` | 0 for kickoffs, else 4 x (yards to go - 1) + down |
| `a` | 0 for nobody, else 1 + index of the target, runner or kicker (the passer on a sack) |
| `w` | Home win probability before the snap, 0 to 90 for 0 to 100% |

`periods` is how many plays each quarter or overtime has. `pass` lists each change of passer: from which play, and who (both teams in one list).
Characters stand for numbers in the order of `ALPHABET` in `sim/export/replay.py`. Drives and box scores are rebuilt from the plays, so they cannot disagree with them.

Win probability is fitted to the same game's own sims: how often teams in that spot went on to win.

## Playing a game again

`sim-engine.js` is the engine of `sim/engine/game.py` and `cast.py`, one game at a time, in the visitor's browser. **A change to those two files must be made there too**; `sim/tests/test_rerun.py` compares them.
Its games never leave the page. Files are written by `sim/export/rerun.py`.

`engine.json` holds the league's tables: `curves` (quantile tables, as `at`, the row each situation uses, and `rows` of `[value, how many, ...]`), `rates`, `logits`, `events` (real kicks and penalties, `[..., how many]`), `usage` (snap share tables), `settings` and `edges`.
The first run of a week writes it and later runs keep it, because the tables hardly move within a week. Raise `FORMAT` in both `rerun.py` and `sim-engine.js` when its contents change, and the next run writes it again.

`setup` in a game file: `engine` (that file's path), `playoff`, `pull` (fourth quarter only: what each point of lead, up to `cap`, takes off an offense's shifts; missing in older files, which had none), `shifts` (`name: [home offense, away offense]`), `weather` (null, or 100 versions of how the weather moves those shifts), `sides` (each team's `players`, quarterbacks first, and `kicker`), and `win` (weights of the win probability model per slice of time left).
A game file without `setup` comes from before this existed, and the page hides the button.
Player numbers from these games are the simulator's own, before the pull toward the book's line.

### The rest of a live game

`SimEngine.prepare(engine, setup, live)` starts from a game under way instead of the opening kickoff; `live-sim.js` reads that state from ESPN's game summary. `live` is `{start, sides}`:

- `start`: `score` `[home, away]`, `quarter` (5 and up is overtime), `clock` (seconds left in the half), `off` (0 home, 1 away), `down`, `togo`, `yl` (yards to the end zone), `timeouts` `[home, away]`, `secondHalf` (who receives its kickoff), `kick` (1 when `off` receives a kickoff next, 2 when it kicks after a safety), `running` (the clock moves between plays), `touchdown` (the side whose try is still to come), `drives` (finished overtime drives).
- `sides`: for each team, `qb` (who throws now), `out` (names taken out) and `seen` (`{name: {targets, carries}}` so far). A player's share of the throws moves toward today's as if his usual share were worth 70 team targets, and of the runs as if it were worth 25 carries (`LEARN`, fitted on 2022 and 2023).

`Game(start=)` and `Cast.resume` do the same in Python. The test on past games is `python -m sim.backtest.live`.

## Track record file

```
{"schema": 1, "sample": false, "updated": "...", "from": "2026-09-10", "to": "2026-12-22", "lines": "last"|"open",
 "stats": [{"stat": "all", "n": 5252, "brier": {"sim": .., "old": .., "book": null}, "crps": {"sim": .., "old": ..},
            "inside": {"50": 0.51, "80": 0.80},
            "calibration": [[average chance, how often it hit, props], ..],
            "clv": {"n": 4100, "toward": 1980, "away": 1650, "move": 0.12}}, ..],
 "games": {"n": 224, "margin": {"sim": 9.8, "line": 9.6}, "total": {"sim": .., "line": ..}, "win_brier": {"sim": .., "line": ..},
           "ats": [won, lost, push], "ou": [won, lost, push], "calibration": [[..], ..]},
 "weeks": [{"season": 2026, "week": 15, "n": 310, "brier": {"sim": .., "old": ..}, "live": true}, ..]}
```

- `stats` has one entry for `all` and one per player stat. `calibration` is on P(over).
- `brier.book` needs prices, so it stays null while we use free lines. The coin-flip score is always 0.25.
- `clv`: of the props where the sim leaned one way at the opening line, how many lines later moved toward it or away from it. The rest did not move. `move` is the average move toward the sim, in units of the stat's typical spread.
- `weeks[].live` is true for a week graded from projections published before kickoff, and false for a backtest.
- Any missing number is null. The page says "not yet" and draws nothing for it.

## Past edges file

Written by hand with `python -m sim.backtest.edges <score files> --out data/sim/edges.json`; the scheduled runs don't touch it. `data/sim-nba/edges.json` has the same shape and comes from `python -m nba.edges grade --out data/sim-nba/edges.json`.

```
{"schema": 1, "from": 2021, "to": 2026, "games": 1583, "sims": 1000,
 "markets": {"spread": {"n": .., "record": [won, lost, push], "sim": average chance, "book": .., "said": .., "got": .., "range": [low, high]}, "win": {..}, "total": {..}}}
```

`said` and `got` are the average result per $1, expected and real, and `range` is the 95% range of `got`. A market nobody would have bet has only `"n": 0`.

## NBA files

`data/sim-nba/` has the same layout, written by `nba/export.py`, and the page tells the two apart by `meta.league` (`"nba"`) and by game ids that start with `nba-`. What differs:

- `kickoff` is the tip. `meta.lineups` (and `lineups` in the list) is true when the run used both announced starting fives. `meta.out[]` adds `injury` and `minutes`, his average over the team's last five games, and `per_game`, his average in the games he played this season (null if none), which a long absence doesn't shrink.
- `meta.waiting` is `{"home": {"report", "players"}, "away": ...}`: whether the team has yet to file its injury report for this game, and its players (`id`, `name`) in doubt who would play 15 minutes or more. `players[].waiting` is a list of why his numbers can still move: `"report"` (his team hasn't filed), `"own"` (he is in doubt or doubtful) and `"teammate"` (one of those players). It is left out when nothing is open, and always once both lineups are out. A file without `meta.waiting` was made before this was added on 2026-12-31. In doubt is a chance to play from 10 to under 90%, so a probable man isn't. A settled projection is not a better bet: DraftKings' close still beat those a little.
- `p_play` is the chance his injury status gives him. Before his team reports, a man on no list misses a few sims all the same (`nba/early.py`), but it still says 1.
- Before a team reports, the replay's `names` and `setup`'s players can end with a "Reserve": one man for all those nobody expects. He plays and scores, and isn't in `players`.
- No weather, snaps or first touchdowns. `setup` has its own layout, see "Playing an NBA game again".
- Replay files hold 24 sims. `kinds` names the events and `codes[]` is `[side, kind, n]`: n is the points of a basket or a missed shot, and made + 10 x shots for free throws. Per sim, `k` is the code, `c` the seconds since the event before (or the start of the period), `a` the player's place in `names` and `w` the home team's chance of winning after it, in 90ths. The simulator has no shot locations, so the page makes them up and says so.
- Player stats are MIN, PTS, REB, AST, 3PM, PRA, P+R, P+A, R+A, STL, BLK and TOV. `players[].minutes` is `{projected, recent}`.
- `line.price` is `[over, under]` in American odds, `line.book_over` the chance in that price without the book's cut, and `line.raw` the simulator's own chance. When only "20 or more" prices exist, the line is the one nearest even and the under price is null. `alts` are `[line, over, push, price of the over]`.
- `players[].first_basket` is `{p, starts, price}`: the chance that he makes the first field goal if he starts, the share of sims he starts in and DraftKings' price, or null. `players[].double_double` is `{p, raw, price}`: the chance shown, the simulator's own chance and the price. Either is left out when it is close to nothing or not known.
- `joint.from` is where the first band starts. Lower scores are counted in it.
- `past/<espn id>.json` keeps every prop's line, prices, raw chance and shown chance from the last run before the tip, plus `first`, the line and chance when we first published them. `health` keeps the injury reports the runs saw, per listed player and oldest first, one entry per change: `[when, status, injury, expected return, 1 if DraftKings offers his props, 0 if not or null if not known, the chance to play we gave him]`, with `"report"` at the end when the word came from the NBA's own report (`data/news/nba-report.json`). A null status means he left the list. Files from before this was added on 2026-12-26 have none. Game files are deleted after three days; these stay.
- `past/<espn id>.json` also keeps `inputs`, what a run knew, so that `nba/challenger/shadow.py` can forecast the same game from the same facts. It is a list of at most two entries, the first run that had props and the newest (one when they are the same). Files from before this was added on 2026-12-27 have none. An entry is `{at, lineups, home_by, total, season, season_type, teams, who, means, minutes, props}`. `teams` is `[home, away]` as ESPN ids. `who` is `{"home": [...], "away": [...]}`, one row per player the run took as available, `[player id, name, position, chance to play, 1 if announced as a starter, 0 if not, null before the starters are out]`, in the order the run used them. Those are exactly the players it simulated: everyone on the team who is not in a row was out to it, and a low chance does not take him off. `means` is `{"<player>|<stat>": the simulator's mean when he plays, before the pull to the line}` for the props that had a line, `minutes` is `{"<player>": mean minutes when he plays}`, and `props` is that run's `props` as above. Nothing on the site reads `inputs`.
- `graded.json` holds sums per graded game, and `record.json` is rebuilt from it and from `nba/params/backtest.json`. `crps` is null there.

## Playing an NBA game again

`setup` in an NBA game file, about 12 kB, holds everything `nba-engine.js` needs to play that game in the visitor's browser, so there is no separate engine file. `nba/rerun.py` writes it from the run itself, after its teams were aimed at the betting line. `nba-engine.js` is a copy of `nba/engine.py`, one game at a time: change both together. `nba/tests/test_rerun.py` compares them.

- `format`: goes up when the page's engine needs something older files don't have.
- `rules` and `noise`: `RULES` and `Noise` in `nba/engine.py`. Files from before 2026-12-31 have no `trouble`, `careful`, `busy`, `fade` or `warm`, and are played by the older rules. `average`: the league average of each rate for five players on court. `pace`: above 1 is faster.
- `shape`: `durations` (chance of each length in seconds, by how the possession began), `starters` and `bench` (share of each two-minute stretch on court, by target minutes), `blowout` and `margins`.
- `sides`: home, then away, each `{shot, turnovers, trips, threes, players}`. A player is `{name, minutes, spread, starter, play, fit, rates}`, with `rates` in the order of `RATES`.
- `win`: the home team's chance of winning at `left` seconds to go is the logistic of `a + b` x its lead.

Games played this way come from the simulator alone. The pull of player props toward the book's lines is not in them, as in the NFL. Files from before this was added on 2026-12-30 have no `setup`, and the page then shows no button.

## What-if matchups (`data/sim/whatif.json`)

Numbers for a game between any two NFL teams today, about 2 kB (the page reads `whatif-players.json` since Build a Line), made by `sim/whatif.py` after every batch of runs but the ones just before kickoff. The file may be missing.

`{schema, as_of, sims, base, home, spread, teams}`. `teams` goes by nflverse's codes (`LA` and `WAS`, where the site writes LAR and WSH), each `{off, def, today}`. `off` is points the team scores over an average one and `def` points it gives up over an average one, today's injuries included. `today` is how much of the two comes from the players expected to play.

- Home points: `base + off[home] + def[away] + home / 2`. Away points: `base + off[away] + def[home] - home / 2`. On neutral ground leave out `home / 2`.
- Spread: home points minus away points, rounded to a half. Total: their sum, rounded to a half.
- Home win chance: the normal curve at (home points minus away points) / `spread`. Ties are split, so fair moneylines come straight from it.

There is no weather in it, and no rest, travel or betting line.

`whatif-players.json` is written beside it, for games played in the browser with players in or out (`whatif-nfl.js`). `sim/whatif_players.py` describes it: `engine` (the tables to play with), `drift`, `home` and `quality` for every pair, and per team its shifts, players as in `setup`, and `moves`. The page can't offer these games when the file is missing.

## What if with players, NBA (`data/sim-nba/whatif/`)

Written by `nba/whatif.py` after each NBA run, for the Build a Line page (`whatif-page.js`, address `#sim/nba/whatif`). `whatif-nba.js` works out minutes, rates and the lines
from these files and `nba-engine.js` plays the games, all in the reader's browser. It is a second copy of `nba/players.py`, `nba/minutes.py`, `nba/rates.py` and
`nba/strength.py`, so a change there must be made in both; `nba/tests/test_whatif.py` compares them. Nothing a reader builds is saved with the openers or graded.

- `index.json`: `as_of`, `model` (the id of the model file it goes with), `base` (each position's box score a minute), `rating` (points of an average game, home court), `steals` (what every steals rate is multiplied by so that the league's level is right) and `teams`: `name`, `color`, and points `scores` and `allows` against an average team, and `luck` (what evening out three point shooting does to its half of the total).
- `<TEAM>.json`: `players`, everyone on the roster as `features.State.before` sees him, with `chance` to play, `note`, and `worth` (points of margin and of total a minute, `nba/strength.py`). `usual` is the worth of the lineups the team has been playing. `missing`, `absent` and `left` say what the team has lately been without.
- `model.json`: the trees and settings. About 4 MB (1 MB sent) and the same until the model changes. All three have `format`, which must match `FORMAT` in `whatif-nba.js`.

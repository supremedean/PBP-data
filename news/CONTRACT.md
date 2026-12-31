# News and availability, `news/1`

One layer for every league on the site. It collects news and player availability, connects both to ESPN's ids (the ids the site and both
simulators already share), and saves them. It never changes a projection. The simulators read it to decide **when** to run again; what
a missing player does to his teammates stays in each simulator's own tested model.

| File | What it does |
|---|---|
| `news/providers/espn.js` | Reads ESPN's answers into items and player states. Another provider is another file with the same exports |
| `news/providers/nba-report.mjs` | Reads the NBA's official injury report and sets it beside ESPN's list |
| `news/providers/nfl-report.mjs` | Reads the clubs' practice and game report from NFL.com's injuries page |
| `news/model.js` | Provider-free rules: sort into kinds, judge confidence, remove duplicates, rank, compare states. Runs in Node and in the browser as `globalThis.NewsModel` |
| `news/collect.mjs` | Fetches every league, saves `data/news/`, and starts a simulator when a change matters |
| `news/changes.py` | What the simulators read: changes as of a moment |
| `news/effects.py` | The projection before and after a change |
| `news/clock.mjs`, `news/clock.py` | When the books' lines moved, set beside when we read the news |
| `news-page.js`, `news-page.css` | The News & Updates section |

No AI is used. ESPN's lists are structured, and rules sort the headlines. `ai` in `usage` is there so that a cost would be seen if that changes.

## `data/news/<lg>.json`, for `nfl nba cfb cbb nhl soccer`

```
{"schema": 1, "lg": "nfl", "updated": time,
 "sources": {"news": S, "injuries": S, "moves": S},
 "items": [Item, ..],            // newest first, at most 150 (80 injuries, 60 roster moves), at most 14 days old
 "players": {"<espn id>": State, ..},   // everyone listed with something other than active. Empty for a league without a list
 "changes": [Change, ..]}        // newest first, 14 days
```

`S` is `{"ok": bool, "at": last good read or null, "tried": last try, "error": text or null, "count": how many rows, "coverage": "full"|"none"}`.
`coverage` `none` means ESPN keeps no such list for this league (injuries for CFB, CBB and soccer; moves for CFB, CBB and soccer). The page then says so instead of "no injuries".

**Item**: `{id, kind, tags, title, at, seen, confidence, source: {name, url}, teams: [abbr], players: [{id, name}], game: espn event id or null, breaking: bool, change: change id or null}`
- `kind`: `injury`, `lineup`, `roster` or `news`. `tags` may hold `coaching`.
- `at` is when the source says it was published, `seen` when we first read it.
- `title` is ESPN's own headline with a link for articles, and our own sentence made from facts for injuries and roster moves. ESPN's comments, descriptions and article text are **never saved or shown**.
- `confidence`: `confirmed` (the league or club said so), `reported` (a named outlet or ESPN's list), `rumor` (a rumor, a trade or transfer that is only linked, considered or expected).

`dayOnly` is true on roster moves, whose source gives a date and no time. Items made from a change also hold its `from` and `to`.

**State**: `{name, team, pos, status, level, injury, back, at, seen, by, url, club: {status, practice, at} or null, conflict: bool, confirmed: bool, gone: time of a first miss, if any, rostered: when his team's roster last had him, only for a player no longer on ESPN's page}`
- `status` is ESPN's word. `level` is ours: `questionable`, `doubtful`, `out` or `reserve` (`Day-To-Day` and `Questionable` are `questionable`; `Injured Reserve` is `reserve`; `Suspension` is `out`). Nobody with `Active` or `Probable` is listed.
- `at` is the source's time, `seen` when we first read this status, `by` the reporter or outlet named (or "ESPN's injury list"), `back` the expected return date.
- `note` (NBA only, when ESPN's comment names a game): `{to, day, from, seen}`. ESPN's status can stay at Out while the comment has the team's report for tonight. `to` is the level it gives for the game on `day` (Eastern), `from` what we took him for before. When the NBA's report has someone out whom ESPN lists as out too, the note is the report's, with `by` and `url`. It isn't in `changes` or the log, but it starts reruns like one (`noted` in `news/changes.py`).
- `club` is the club's own report, NFL only: NFL.com's injuries page, or nflverse's file when that page can't be read or is a week behind. `conflict` is true when it names a level and ESPN's differs. Neither is dropped.

**Change**: `{id, seen, at, player, name, team, pos, from, to, status, injury, by, url, confirmed: bool}`. `from` and `to` are levels, with `active` for not listed. In a projection's `why`, a healthy quarterback who gets or loses the job goes between `starting` and `backup` instead.
Changes come only from structured lists. **A headline, a report or a rumor never makes one.**

Rules that keep bad reads out:
1. A read with fewer than 60% of the players of the last good one (when that had 20 or more) is refused as `suspect`; the old players stay, the source is not ok.
2. A player who disappears from the list becomes `active` only when he is missing from two good reads at least 5 minutes apart (`gone` on his state holds the first time). An explicit `Active` counts at once. ESPN's NFL page has only each team's 25 newest entries, so a player older than a full list stays. Once a day his team's roster is read, and if he was traded or released he is dropped without a change.
3. A failed source keeps its old rows and its old `at`. Nothing is guessed.
4. The first read of a league makes no changes, since nothing is known about before.

## `data/news/log/<lg>-<YYYY-MM>.jsonl`
Every change, one per line, kept for good and only added to. The NBA openers read it too (`openers/`), so `player`, `name`, `team`, `from`, `to`, `seen`, `by` and `url` keep their names and meaning. A backtest may use a change only from its `seen` time on.

## `data/news/nfl-report.json`, the NFL clubs' practice reports
Every version of each club's report of the current week, from NFL.com's injuries page: `{schema: 1, season, week, teams: {team: [{at, rows: [{name, pos, injury, practice, status}]}]}}`, oldest version first. `at` is when we first saw that version, so a backtest may use it only from then on. A new version comes with any change in a club's table, so a day can have two, and a day whose report equals an earlier one has none. `injury` is often empty until later in the week. Players ESPN's page doesn't list are here too. There are no player ids: match on name and team. A new week starts the file again; git keeps the old ones. Nothing reads it yet.

## `data/news/nba-report.json`, the NBA's official injury report
The league puts out a PDF every quarter hour. Dean chose to use it on 2026-12-27, told that NBA.com's terms bar use of its statistics with gambling. On the night of 2026-12-26 it had 30 changes a median 23 minutes before our read of ESPN. We keep facts only, not the PDF:
`{schema: 1, at: the report's time, url, waiting: {day: [teams that have not submitted]}, told: {day: {team: time of the first report with its word on that day's game}}, days: {day: {team: {espn id: {name, pos, status, to, reason, since, listed}}}}}`. `day` is the game's Eastern date and `team` ESPN's abbreviation. `to` is our level, `active` for Available and Probable. `since` is when the report first gave this status; after a gap, the last report that didn't have it, or three hours back. `listed` means ESPN has listed him since.

`told` starts one more simulation of a coming game whose projection is older (`posted` in `news/changes.py`), also when the report changes nobody. A team that was never seen waiting and lists nobody is not in it.

The collector lays it over ESPN's list for each team's next game, and the result makes changes like any other read, `by` "the NBA's injury report" and `confirmed`. `nba/feed.py` (`official`, `word`) reads this file and decides the same way:
1. The newer word wins: `since` against ESPN's own date. An Out in the report holds for 30 minutes against ESPN, whose writers can still be repeating the report before, and holds whenever a report more than 30 minutes after ESPN's word still says it.
2. A player ESPN listed and then dropped was cleared after the report, unless the report has him Out. When the report clears him and ESPN has just dropped him, he is active at once, without rule 2 above (two reads).
3. A team that has not submitted, and a player who isn't in the report, say nothing. G League assignments are kept here but make no news and don't reach the simulator.
4. A report over three hours old counts for nothing, and one whose layout isn't the known one is refused whole. ESPN's list then decides alone, as before.

## `data/news/clock/<lg>-<YYYY-MM>.jsonl`, for `nfl` and `nba`
The news clock. In the three hours before a game the collector looks once a minute at the DraftKings line on ESPN's scoreboard and adds a row when it moved, left or came back:
`{lg, game: espn id, away, home, start, book, via: "espn", after, seen, from, to, first}`. `from` and `to` are `[home favored by, total]`, or null when no line was shown. The move happened between `after` (the look before) and `seen`. `first` marks the first look of a job, which isn't a move. When no other coming game shows a line either, the feed is at fault and nothing is written. Kept for good and only added to. `LIVE = false` in `clock.mjs` stops it.

`python -m news.clock FOLDER` sets every book's minute prices (the odds database's daily extract, private) beside our log: for each regular who will miss a game, or won't after all, when each book took the game down, moved the line, dropped his props and moved his teammates' props, in minutes before or after our read. `--save` keeps what each book still offered on his teammates at our read, at the rerun and at the last look. That file holds prices and never goes in this repo.

## `data/news/usage.json`
`{"days": {"2026-12-26": {"reads", "requests", "failed", "bytes", "ms", "slowest_ms", "commits", "runs_started", "clock_requests", "clock_failed", "ai": {"calls": 0, "tokens": 0, "usd": 0}}}}`, 30 days.

## When a simulator runs again (`changes.py`)
A coming game is simulated again, by itself, when all of these hold:
1. A change was first seen after the game's published projection was made. A change's `seen` time decides, never a later one.
2. The player has a part in it: 25% of snaps, 12 minutes, or enough projected yards (`role` in `phone/news.py`), or he was listed as out and usually plays that much. Defenders and linemen wait for the next planned run.
3. The simulator reads such a change. For the NFL one side of it must be doubtful, out or reserve, because the clubs' reports decide who is questionable.
4. The published projection doesn't have it yet, and that projection is at least 10 minutes old.
5. In the NFL it is the team's next game, because a report is about one week.
A planned run always comes first. An NBA game simulated within 5 minutes of a regular going out or coming back runs once more 10 minutes later, because the books may not have moved yet (`settling`). NFL games don't, because each of their runs buys player prices.
A simulator run that waits asks git every 10 seconds whether the collector pushed news for its league (`Arrivals`), and looks every 10 minutes in any case. `LIVE = False` in `changes.py` stops runs for news and nothing else.

## How fresh
Old is judged from the source's `at`: over 3 hours is `stale`, over 45 minutes is `stale` for the NFL and NBA when that team plays within 6 hours, and never read is `unavailable`.
The page also asks ESPN for headlines when it opens, so those are newer than the saved file. It says which.

## `<game>.updates.json`, beside a simulator's game file, written by `effects.py`
```
{"schema": 1, "game": id, "updates": [{"at", "why": [Change, ..], "line": [[home_by, total] before, after],
   "score": [[home, away] before, after], "win": [home before, after], "before_at", "players": [[id, name, team, stat, before, after], ..]}, ..],
 "baseline": {"at", "home_by", "total", "score", "win", "players": {id: {"name", "team", "stats": {stat: mean}}}}}
```
`unlined` names teams whose player lines were left out because they were read before the news: both simulators pull a player most of the way to his line, so an old one would undo the change. It ends with the next run that has newer lines. If a game's last run before the start is such a run, that team's props have no line and are not graded. That should be rare, because every run reads the lines again first. The first line of each prop is kept through it. `baseline` is the last projection published before the first change and never changes after that. The game's index row names the file as `updates`. `why` can hold a change without a `url` that the simulator saw at ESPN before the collector did.
A before and after can also include a move of the betting line or weather, so `line` is there to show it.

## Where the site shows it (`news-page.js`)
Today reads both `index.json` files and the `updates.json` of games that haven't started or began in the last five hours. Nothing extra is saved for it.
- **Under a game in the list:** the regulars (24 minutes a game, or about 30 yards) who were ruled out or came back over all its updates, and the line from before the first one when today's differs by a point, or the total by two. Out and back in shows nothing. A line that moved with no news in our files shows nothing either.
- **What changed:** one entry per update, two days back, newest first, each with its source.
- **Injuries on a game page** are ordered by usual playing time times how sure the absence is (the simulator file's `snap_share`, `minutes`, `absent[].usual`, `meta.out[].per_game`), quarterbacks first. Three to five show and the rest fold. Without a simulator file they stay ordered by status.

## `scenarios` in a game file
For a regular on an injury list whose chance to play is between 5% and 95%: `[{id, name, team, p, players: [[id, name, stat, if he plays, if he sits], ..]}]`, counted from the same simulated games. Nothing is assumed: the simulations already draw him in or out.

## When the page hides a game's edges (`hold.js`)
Books take a game down or move its line within minutes of news, often before ESPN's list shows it. Until the game is simulated again our old numbers beside the new line look like an edge. So the page leaves the game out of the prop board, "Sim against the line" and "Biggest edges", its preview and the player pages' fair prices, and says why, when:
1. DraftKings shows no line for a game that had one when it was simulated. Skipped while one of the teams is playing another game, and when ESPN's scoreboard shows no line for any other coming game.
2. Or DraftKings' spread is 2.5 points or more, or its total 4 or more, from the line the run was aimed at.

The line comes from ESPN's scoreboard when the page opens. The simulator's pages look again once a minute; the preview and player pages only when opened. If ESPN has none, the `prices` branch file counts when it was read after the run, and there a game is down only when FanDuel is missing too. Otherwise only DraftKings is watched, because the runs aim at its line. Nothing is saved: picks, projections and grading don't change. A list that is hidden comes back with the next simulation, or when the line returns to where it was.
On the minute-level prices of 2026-12-26 (29 games) this hid one game, Thunder at Rockets, from 23:19 UTC, when DraftKings took it down, to the rerun at 23:39. That replay takes ESPN to drop a line when DraftKings does, which hasn't been seen yet.

## How soon we hear

While a job waits between reads it looks at the injury list of each league with an NFL or NBA game in the next day, once a minute. When a status or a note about a game changed, or the NBA has a new official report, the full read comes at once instead of up to 10 minutes later, though never twice within a minute for ESPN's lists. The report is asked for every 3 seconds from 3 to 30 seconds after each quarter hour, then once a minute until it is there. When this folder's code changes on main, the job hands over to a fresh one after its next push.

The news is read round the clock: every 10 minutes, or 5 in the 90 minutes before an NFL or NBA game. A job stays 320 minutes and then starts the one that follows it. If that start fails, `sim/watch.py` starts one after a quiet hour. When nothing could be published three times in a row, or one league's read broke three times in a row, the job ends red, which `sim/watch.py` reports, and a fresh one tries again.

A projection's `why` names the level each simulator file used (`out`, `doubtful`, `questionable`, `active`), so a doubtful player is never called out.

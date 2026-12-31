# Our own opening lines

Our spread, total, moneyline and player props, saved before the books open theirs, and then compared with what each book opened and closed at.
Nothing here goes into the simulators, and no book's number goes into our openers. Files are on the `openers` branch, not on main.
The branch is one commit that is replaced each time, because its past would keep the books' prices, and their source doesn't allow a public archive.

- `run.py`: the job. Saves a line of ours once (major news can replace it, below), watches the books on the `prices` branch, and grades.
- `lines.py`: one line of ours and what the books did with it.
- `record.py`: the daily tracking.
- `first.py`: the NBA's first basket, tracked apart from the other props.
- `nba.py` (36 hours before the tip, and again when a team has played or handed in its injury report since, until a book is up) and `nfl.py` (Mondays at 6 am Eastern, or Tuesday at 10 am for teams that play Monday night; Tuesday for all until 28 December 2026: props for the week about to start, game lines for the week after, because
  books have the coming week's up by then): where our numbers come from. A league runs once it has a module here.
- `log.py`: the forward log, groups of bets fixed before the first one ([LOG.md](LOG.md)). `picked.py` is its group E, the saved picks with an edge of 6 points or more.
- `sample.py`: invented files in the same shape, for building the page.

## Files, by league

`index.json` lists the games: kickoff, teams, file, when ours was saved, and for each game market [our line, our chance, their open line, their fair
chance, their close line, their fair chance].

`games/<game>.json` has `ours` (`at`, `props_at`, and `early` when a book was up first; a prop can also carry its own `early`), `market` {SPREAD, TOTAL, ML} and `props`, a list. Each of
those is a row:

| Field | |
|---|---|
| `line`, `over`, `avg` | Our line, our chance of the over there, and our average. SPREAD is the home team's line, "over" means the home team covers, and `avg` is written as a line too, so a home team we have winning by 4.5 on average is -4.5. ML has no line and "over" is a home win |
| `ladder` | [line, our chance of the over] at half points |
| `books` | For each book, `open` and `close`: [read at, line, its fair chance of the over, **our** chance at that line or null, price of the over, price of the under]. Prices are American and are deleted a week after the game; for ML they are home and away. Lines saved in the job's first hour (2026-12-27) have no prices, and a book that prices only one side isn't saved. `early: true` means it was up before ours |
| `open`, `close` | The first four over all books, then how many there were. `open` is the first time any book had it |
| `bet` | The one bet at the open: [book, side, line, price, our chance, expected profit per dollar, read at, edge, corrected chance, corrected edge]. The edge is our chance minus the one the price implies (the book's cut left in), as on the rest of the site. The corrected pair is null for lines without a tested correction. Null when ours wasn't first or no side had an expected profit |
| `worth` | Props with a bet only: what it was worth at the newest look in the last 45 minutes, from `oddsdb/closing.py`: the closing fair chance of our side at our line, the expected profit at our price, and whether enough books were there (`ok`) |
| `result` | The player's number, the total, or the home margin. "void" when he didn't play |

The difference to sort by is our chance at a book's line minus its fair chance: `open[3] - open[2]`.

**Corrected chances.** Past edges were about three times too big, so `trust` in the game's file says how far from a book's fair chance toward ours to go, in log
odds: corrected = sigmoid(logit(fair) + trust x (logit(ours) - logit(fair))), with both kept between 0.005 and 0.995. It has `props`, `game` or single stats, which go before `props`; a missing one has no
tested correction, so show none. NBA props have one (the test is in nba/REPORTS.md), and so do nine NFL stats whose books keep both sides near even (sim/REPORTS.md). NFL catches,
touchdowns, interceptions, carries and kicking have none, because there the books move the price and we have no past prices to test against. It never changes our lines, the marks or the daily top lists.

**First basket (NBA).** `first` in a game's file lists likely starters: `player`, `name`, `team`, `over` (our chance that he makes the first basket if he starts), `starts` (his chance to start),
and `books`, `open`, `close`, `bet` and `result` as above, with null for the line and the under price. Books sell only the yes side, so their fair chance comes from their whole list,
or from a usual cut of 17% when the list has fewer than ten players. `result` is 1, 0, or "void" when he didn't start (books refund that), and it is missing if the plays never came. FanDuel
and Hard Rock come from the `prices` branch and DraftKings from ESPN. Games saved before 27 December 2026, 05:30 UTC have no `first`.

`record.json` has them as `first_basket`, never inside the prop totals or the top lists; null before the first result. `bets` has totals at an expected profit of 0, 10 and 20% or more: `n`, `void`,
`won`, `said`, `hit`, `units`, `range`, `moved` and `toward_us` (how often the price of that book then moved our way) and `at_close` (what the bets would earn on average if the closing price, cut
removed, were right). `books` has the same by book, and `recent` the latest bets. On past prices the bets were about level and only the 20% ones looked promising, so there is no proven edge.

**Major news.** Our lines are made again when major news lands before any book has anything up on the game. The new ones are the opener: `ours`, `market` and `props`
are always the ones that count. `versions` holds the first ones, whole (`ours`, `market`, `props`), and `reworked` lists each change: `at`, `why` [{player, name, team, from, to,
seen, by, url}], and the game lines `before` and `after` as [our line, our chance]. `index.json` has the time of the last change as `reworked`, or null.
Once any book has one line up, nothing changes. If a book turns out to have been up before a change, that change is taken back and marked `undone: true`, and the older lines count.
In the NBA news is major when a player who usually plays 20 minutes is ruled out or comes back (his chance to play moves by half or more; "questionable" alone isn't enough).
Every look, 5 minutes apart, reads ESPN's injury list and the NBA's report for the games still waiting, besides the news log: the news job can be hours apart at night. A comeback counts only from the log, which waits for a second read.
"Up" also means DraftKings' line on ESPN, which can come before the `prices` branch has the game.
`ours.who` has each player's usual minutes and chance to play when our lines were made. In the NFL it is the same for the quarterback we have starting and for backs, receivers and
tight ends who usually play half the snaps. "Out" and "doubtful" are about a team's next game, so for the week after only injured reserve counts. In the last week of the NFL season `ours.rest` lists teams whose seed is settled or that only play for small seeds: they mostly rest their regulars (sim/REPORTS.md, "Playoff stakes"), so their players get no props of ours.
There `who` is [usual share of snaps, chance to play, name, team], by ESPN's player id, while props go by the league's own.

NFL props come when books already have the game's spread up, so there each prop can still be made again until any book has that prop. Such a row has its own `at` and `model`, and `was`: the lines before it,
the first one whole and followed like the others. A prop he no longer gets is moved to `dropped`, and the entry in `reworked` says `part: "props"` and how many `props` changed. If a book turns out to
have had the prop before, the older line counts again.

`record.json` has `all` {game, props}, `stats` and `days`, each with the same totals: `lines`, `graded`, `chance_gap` (how far our chance was from the
books' at the open), `open_to_close` and `ours_to_close` (average distance in points), `moved` and `toward_us` (how often the books' line then moved
our way), `miss` (average distance from the result for ours, open and close), `brier` at the books' opening line, and `bets` at an expected profit of 0, 3
and 6% or more, with units and a 95% range that counts a game as one piece of evidence. `bets` at the end lists the latest ones.

`by_book` compares our lines with each book's own openers: a list of {`book`, `game`, `props`}, where `game` or `props` is null before its first result and a book with neither
is left out. Each has `lines` (all it had, graded or not), `graded` (moneylines apart), `games`, `miss` {ours, open, close} on that book's lines only, `lead` [how much closer to the result ours was than
the book's opener, low, high] with the same 95% range (above 0 means ours was closer; low and high are null with one game), and `brier` {ours, book, n} at the book's opening line. Books sell different
lines, so never rank them by `miss`: compare `ours` and `open` in one row, or books by `lead`.

`edges` splits the bets by edge: under 3 points, 3 to 6, 6 to 10, 10 to 15, and 15 or more, each with what we said they would win (`said`) and what they won (`hit`).

`corrected` has the same bets with a corrected edge of 0, 1, 2, 3 and 4 points or more, where `said` is the corrected chance. Null without a correction.

`reworked` says whether the news helped: `games`, and the same totals for our lines `after` it and `before` it, each split into `game` and `props`, on lines both had. Null until there is one.

`top` has the same totals for the day's `10` and `25` biggest player prop edges, and `days` with each list. A list is locked in `top.json` when the first game of
the day (Eastern) starts, holds one line a player, and is ordered by expected profit at the opening price.

`bets/<month>.json` has every graded bet, voids included, as rows under `columns`; after the first 16 come when the price was read, the model version, the book's fair chance then,
the closing fair chance and expected profit (props only, null without a good close), and the forward log's group. `bet_files` in `record.json` lists the months. The marks of 0, 3 and 6% are expected
profit (`gain`), not `edge`.

## What counts

Only lines the books opened after ours was saved count; `early` counts the others. A book's opener is the first line this job saw, which can be up to
an hour or two after the book posted it, so a bet "at the open" uses a price that was really there, but maybe not the very first.

Until 27 December 2026 the expected profit on a whole-number line took the chance of a push off twice, so it was too low there and some bets were missed. Bets saved before the fix stay as they were.

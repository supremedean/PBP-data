# The forward log

Eight groups of bets, each fixed before its first one went in: A, B and C on 27 December 2026, D and E for games from 28 December, F and G for NFL games from week 18 (from 5 January 2027, 3 am Eastern), H for games from 1 January 2027, 3 am Eastern. The question is whether any of them would make money, and the answer is
what they were worth at the closing price. `log.py` writes them down as they happen, on the `openers` branch in `<league>/log.json`. The totals are in `record.json` under `log`.

| | Group | In when | Judged after |
|---|---|---|---|
| A | NBA opening props | Our opener was saved first, and at the first look the bet has a corrected edge of 2 points or more. One a player and game, the largest corrected edge | 150 games and 500 bets with a closing price |
| B | NBA teammates after news | A man who usually plays 28 minutes or more is ruled out (he wasn't before), the simulator has run this game again because of it, and this is the first look at the books after that run, within an hour of it. Overs on points, rebounds, assists and their sums, with 10% or more expected profit by the simulator's own chance, at the best of the books. One a teammate, the largest | 100 pieces of news with a bet that has a closing price |
| C | NFL unders | The opening bet is an under at 65% or more by our own chance, in ATT, CMP, PASSY, RECY, RUSHY, LONGREC, LONGRUSH, RUSHRECY or PASSRUSHY. One a player and game, the largest gap to that book's fair chance | Next season (2027). This season's bets are kept but settle nothing |
| D | The simulator's daily ten, NBA and NFL apart | The prop is on its day's list (`data/picks/<league>/days`), at the first look at the books after that list was saved. The best price at a US book for exactly the listed line and side. One a player and game, the first one listed, also when it later leaves the list | 300 bets with a closing price from 50 games, in each league |
| E | The picks we'd bet, NBA and NFL apart | Every saved player prop (`data/picks`, live, as locked at the start) whose own simulator chance is 6 points or more above the chance its saved price needs to break even. One unit at that price. Games that start from 28 December, 3 am Eastern | 1,000 settled bets in that league, then 2,000 and 4,000 |
| F | NFL catches unders | At the first look with a DraftKings line on a player's catches, after our opener was saved, the line is 1.5 or more and our own chance of the under is 60% or more. DraftKings' price then. One a player and game | 400 settled bets |
| G | NFL unders in wind | Outdoor stadium (movable roofs don't count), a forecast wind of 10 mph or more over the game, no older than 26 hours before kickoff. The under on the total at the first look at the books from 26 to 18 hours before kickoff at which that holds (a forecast that turns windy later doesn't count), at the highest line of the US books, best price. One a game | 100 settled bets |
| H | Every flagged bet, NBA and NFL apart | A saved player prop (`data/picks`, live) whose own simulator chance is 6 points or more above what the best US price for exactly its line and side needs to break even, at the first look at the books after the run where that holds, up to the start. One a player and stat | 1,000 bets with a closing price from 100 games, in that league |

## Rules

- A bet is never changed or dropped. Only `close`, `result` and `units` are filled in later. Nothing read before the log's start, 27 December 2026 at 3 am Eastern, goes in, neither news nor prices. For D the start is 28 December at 3 am Eastern.
- `value`, the average expected profit per unit at the closing fair price, decides. Its 95% range counts a game as one piece of evidence. A group whose range isn't above zero when it may be judged is not a betting product.
- Results (`units`) are shown beside it. They are far noisier and don't decide.
- `code` is the version of this code, `model` that of our numbers. A model that changes doesn't start the count again, but the groups can then be split by it.
- The limits, stats and marks above stay. A new idea is a new group with its own start, and `RULES` goes up if any rule has to be repaired.

## Groups F and G

What was left of about 240 ideas for game lines and props tested on 31 December 2026, and neither is proven. Both are judged on `units`, at the price taken.

- F: unders on catches with our chance 10 points or more from even won 59.7% of 531 in weeks 1 to 9 of 2026 and 61.3% of 382 in weeks 10 to 16, and needed about 56%. It missed the mark set for the first half, and it was noticed as one of 145.
  At the last line the same picks only broke even, so all of it lies in the first price. It pays when the average return is above zero by 1.65 standard errors and the closing value is above zero too. `best` is the best US price for that line at the same look,
  and the bets priced -150 or better are counted apart as a second look.
- G: 10 mph or more a day ahead returned +6.9% on 136 games of 2024 to 2026 (0.8 standard errors). Wind of 13 mph or more measured at the game returned +5.6% on 729 games of 1999 to 2016 (1.6). It pays when the return is above zero by 1.65 standard errors. There is no closing value, because
  `oddsdb/closing.py` scores player lines only. Our own number has no part in it, so `chance` is empty.

## Group H

Dean asked on 31 December to track every bet we'd flag against the closing line. D follows ten a day and E the last price before the start, where the closing value is little more than the book's cut. H takes the price at the moment a bet is first flagged, which is when someone would make it.

- `value` decides, as in the rules above, and it is looked at once: when its range is above zero at the first save with 1,000 closed bets from 100 games, flagged bets beat the close. Anything else is no. That answer is written into `log.json` as `judged` (`look` in `record.json`) and never worked out again, whatever settles or is corrected later.
- What it is up against: replayed on the prices saved from 26 to 30 December 2026, the same rule gave -2.2% on 1,340 NBA bets (32 games) and -3.0% on 278 NFL bets (11 games). Any prop at the best US price gave -4.5%. Those games chose nothing here, but they don't count.
- Left out because nothing says what they were worth at the close: touchdowns, first baskets and double-doubles (mostly sold on one side), and spreads, totals and winners, none of which had reached 6 points by 31 December.
- `split_up` shows it by size of edge (6 to 10, 10 to 15, 15 or more), by day, and by whether the player's projection still waited on news when it was flagged (`waiting` and `settled`; NBA picks saved since 31 December, 20:10 UTC, say so, and bets without it are in neither). Those are for looking and settle nothing.

## Changes to our numbers

- 2026-12-31: NFL openers are aimed at a better spread of our own (`sim/models/handicap.py`). Bets already in the log stay as they are, and `code` on each says which version made it. The rules didn't change.

## A bet

`group`, `rules`, `league`, `season`, `game`, `espn`, `kickoff`, `player`, `name`, `team`, `stat`, `side`, `line`, `book`, `price`, `at` (when the price was read), `chance` (ours, pushes left out),
`fair` (that book's, its cut removed), `gain` (expected profit per unit), `edge`, `corrected`, `corrected_edge`, `model`, `code`, `close` (null, or what `oddsdb/closing.py` says at the newest
look in the last 45 minutes; it counts when `ok` is true), `result` (his number, or "void" when he didn't play), `units`, in D `listed` (its rank, when the simulator ran, when the list was saved and the price shown on it), in H `as_of` (when the simulator ran) and `waiting` (the news it waited on: `report`, `own` or `teammate`; empty when nothing, null when the picks don't say), and in B `news` with who was out, when ESPN dated it, when we read it and when the simulator ran.

`news` at the end of the file has every piece of news that was acted on: the prices seen and the bets made, which can be none. `late: true` means the first prices after the run came more than an hour later, so it doesn't count.

The correction in A was tested on DraftKings' opening props only, and B uses the simulator's own chance, whose edges are known to be too big. That is why the closing price decides.

In D, `chance` is the simulator on its own, which is what the list is ranked by, and `corrected` is the chance after the pull to the line, which is the one the site shows. The books counted are DraftKings, FanDuel, BetMGM,
Caesars, Fanatics, BetRivers and Hard Rock. `listed` at the end of the file has every listed prop that was looked up, with how many of those books had the stat (`books`) and how many had that line (`same`). With none at that line there is no bet, and `no_price` counts these,
because a list whose lines are gone by the time you look isn't worth much either. While none of them has the stat, it waits for the next look. A game needs a page of our openers to be followed, so NFL games count from week 17 on.
The ten are the simulator's biggest disagreements, not bets it calls good, so losing about the books' cut (some 6%) is what to expect if it knows nothing they don't.

## Group E

Dean's point of 28 December: we choose what we bet on, so success isn't beating the book on every line, it is whether the bets we'd make earn money. The mark of 6 points was picked after seeing 25 to 27 December,
where it had done well, so those days don't count.

- **What decides** is `units`, what the bets returned at the price saved with the pick. The group *pays* when the average return is above zero by 2.5 standard errors and the closing value is above zero too.
  It *loses* when either is below zero by as much. Anything else is *not settled* until the next look, and after 4,000 bets not settled counts as no. 2.5 is used instead of the usual 2 because there are three looks.
- The closing value needs a closing price on at least half of the bets, or the group can't pass.
- `looks` in `record.json` has each look: `return` and `value` for each unit, and `give`, how far off the return could be. A look uses the games that filled it and stays as it was, apart from stat corrections.
- Several props of one player or game can be in it. They win and lose together, so a game counts as one piece of evidence. About 20 bets come from an NBA game, so 1,000 bets are only some 50 games, and "not settled" is the likeliest first answer.
- `picked.py` writes a bet down once the pick has its result (`picks/grade.py`), because only then is the pick surely the locked one. Until then `closing` in `log.json` keeps the last value before the start.
  `at` is when the simulator ran, `book` is "saved" (the price on the pick), and `chance`, `corrected` and `fair` are the pick's `sim`, `win` and `book`. A game doesn't need a page of our openers.
- The mark, the price and the looks stay. Another mark would be a new group with its own start.

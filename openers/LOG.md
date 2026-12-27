# The forward log

Three groups of bets, fixed on 27 December 2026 before the first one went in. The question is whether any of them would make money, and the answer is
what they were worth at the closing price. `log.py` writes them down as they happen, on the `openers` branch in `<league>/log.json`. The totals are in `record.json` under `log`.

| | Group | In when | Judged after |
|---|---|---|---|
| A | NBA opening props | Our opener was saved first, and at the first look the bet has a corrected edge of 2 points or more. One a player and game, the largest corrected edge | 150 games and 500 bets with a closing price |
| B | NBA teammates after news | A man who usually plays 28 minutes or more is ruled out (he wasn't before), the simulator has run this game again because of it, and this is the first look at the books after that run, within an hour of it. Overs on points, rebounds, assists and their sums, with 10% or more expected profit by the simulator's own chance, at the best of the books. One a teammate, the largest | 100 pieces of news with a bet that has a closing price |
| C | NFL unders | The opening bet is an under at 65% or more by our own chance, in ATT, CMP, PASSY, RECY, RUSHY, LONGREC, LONGRUSH, RUSHRECY or PASSRUSHY. One a player and game, the largest gap to that book's fair chance | Next season (2027). This season's bets are kept but settle nothing |

## Rules

- A bet is never changed or dropped. Only `close`, `result` and `units` are filled in later. Nothing read before the log's start, 27 December 2026 at 3 am Eastern, goes in, neither news nor prices.
- `value`, the average expected profit per unit at the closing fair price, decides. Its 95% range counts a game as one piece of evidence. A group whose range isn't above zero when it may be judged is not a betting product.
- Results (`units`) are shown beside it. They are far noisier and don't decide.
- `code` is the version of this code, `model` that of our numbers. A model that changes doesn't start the count again, but the groups can then be split by it.
- The limits, stats and marks above stay. A new idea is a new group with its own start, and `RULES` goes up if any rule has to be repaired.

## A bet

`group`, `rules`, `league`, `season`, `game`, `espn`, `kickoff`, `player`, `name`, `team`, `stat`, `side`, `line`, `book`, `price`, `at` (when the price was read), `chance` (ours, pushes left out),
`fair` (that book's, its cut removed), `gain` (expected profit per unit), `edge`, `corrected`, `corrected_edge`, `model`, `code`, `close` (null, or what `oddsdb/closing.py` says at the newest
look in the last 45 minutes; it counts when `ok` is true), `result` (his number, or "void" when he didn't play), `units`, and in B `news` with who was out, when ESPN dated it, when we read it and when the simulator ran.

`news` at the end of the file has every piece of news that was acted on: the prices seen and the bets made, which can be none. `late: true` means the first prices after the run came more than an hour later, so it doesn't count.

The correction in A was tested on DraftKings' opening props only, and B uses the simulator's own chance, whose edges are known to be too big. That is why the closing price decides.

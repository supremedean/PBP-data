# Grading the flagged prices: rules

Written 2026-12-27, before any logged flag had a result. The code is in `grade.py`. Changing a rule restarts the count.

**The question.** When one book's price is out of step with the others, would taking it have paid?

**The bet.** A dollar on each prop side the first time a save of the price-only run sees it flagged, at the flagged book offering the most
then. One bet per player, stat and side. Flags are defined in `combine.py` (3% or more expected against the others at the same line, 6% when
their lines had to be moved). Saves are not every price: they come after each simulator run, every 6 hours, and on every new price in the last
3 hours. So this grades what the run saw, not every flag that ever appeared. Flags from before this log began are not added.

**The score.** `value`: expected profit per dollar at the closing fair chance, from the run's last save, with prices read within 60 minutes
before kickoff and at least 15 minutes after the flag. It includes the flagged book, which the average trims when five or more books are in it.
`profit`: what the dollar actually made. It is shown, but it is too noisy to decide anything at these counts.

**Groups, fixed.** `main`: same line, at DraftKings, FanDuel, BetMGM, Caesars, Fanatics, BetRivers or Hard Rock. `all`, `same_line` and
`moved` are shown beside it. Add no group after seeing results.

**Pass.** Judged once a group has 300 bets with a closing value from 50 games. It passes if the average value is more than two standard errors
above zero, with a game as one piece of evidence. Otherwise it fails. Only `main` can show anything here; the others are description.

**Limits.** The closing chance comes from the same books, so this says a price beat where the market ended, not that the market was right.
A player who did not play, or a prop the simulator did not save, has no result and is left out. Nobody should assume a flagged price could
still be had, or in what size. Nothing here is shown on the site.

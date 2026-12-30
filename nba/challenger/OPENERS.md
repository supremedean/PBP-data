# The mixed openers in shadow: how they will be judged

Written 2026-12-30, before any game had been compared.

`openers.py` asks what our opening props would have been worth if they were half ours and half the challenger's. The challenger here is the same model as in `SHADOW.md`, fitted once more on 2021-22 to 2025-26
without any fact that comes from a book's line, because nobody has one 36 hours ahead. It sits on the branch `nba-challenger-openers-model`. Each finished game is compared once, from the page our openers job saved:
the challenger only knows the games that were over when our lines were made, and the same list of who would play. The files are on the branch `nba-challenger-openers`, with the totals in `record.json`. The site reads none of it.

On 458 games of 2026-27, looked at on 30 December, the mix beat our openers (Brier 0.2479 against 0.2495, 4.9 standard errors). Those games had been used before, which is why this run exists.

## What counts

- Games that tip from 31 December 2026, 3 am Eastern. Games a book had before us are left out, and so is a prop when any book had it first.
- The chance of the over at the books' opening line, pushes left out. A player who didn't play is void.
- When news remade some props and left others that a book already had, only the remade ones count. The list of who plays is the newest one, so for the others the challenger would know more than we did.
- A bet: the best opening price among the books that opened first, when the corrected edge (0.331 of the way from the book's fair chance to ours, as in `openers/trust.json`) is 2 points or more. Its closing value uses the
  books' joint line in the last 45 minutes, from three books or more.
- Each model hash and each set of rules has its own group. Which version of our own model a game had is saved as `ours`.

## The marks

Judged once, on the first 150 games by tip.

1. The mix's Brier score is below our own with z of -2 or beyond, a game counting as one piece of evidence,
2. no prop type is worse at z of +2,
3. the mix's bets are worth at least as much at the close as ours.

Passing only means asking Dean. Nothing switches by itself. The forward log of the openers (`openers/LOG.md`) is separate and stays as it is.

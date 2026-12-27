# The challenger in shadow: how it will be judged

Written 2026-12-27, before any forecast had been graded.

`shadow.py` saves, for every new NBA game, the chances of the live model, of the challenger and of half and half (the blend), from the same facts. Nothing on the site reads them and nothing live changes. They are on the branch `nba-challenger`; `record.json` there holds the grades. The frozen model is on the branch `nba-challenger-model`, fitted on 2021-22 to 2025-26. 2026-27 games before the quiet run are not a clean test for it, so only games from the run on count.

## What is graded

- The first and the last forecast of each game, apart. A forecast is one live run.
- Props DraftKings priced on both sides. A player who did not play is void and a push is left out.
- Brier score of the chance of the over, pushes left out, for the book's fair chance, the live model's own chance, the chance the site showed, the challenger and the blend.
- Minutes miss, and the miss of the average on points + rebounds + assists.
- A game is one piece of evidence for every z. Lower is better everywhere, so a negative difference favors the new one.
- Each model hash has its own group, and so does each set of forecasting rules (`-r2` after the hash). A new one starts from nothing.

## Who counts as available

The challenger was fitted on games where it was known who sat out. In the quiet run it isn't, so players who are more likely to play than not count as available, for ranks and for what is missing. A doubtful player gets his own numbers "if he plays" but changes nothing for his teammates.

Changed on 2026-12-27, before any forecast had been graded. The first forecasts that day counted doubtful players for everyone; they have the hash without `-r2`, stay in their own group and don't count toward the 150 games. The marks below did not change.

## The marks

Judged once, at 150 games with a graded last forecast (the first 150 by tip). Before that the verdict is "too early".

The blend passes if, on the last forecast:

1. its Brier score is below the live model's own chance with z of -2 or beyond,
2. no prop type is worse at z of +2,
3. its miss of the PRA average is not worse at z of +2.

The challenger alone is judged by the same marks and reported beside it.

Passing only means asking Dean. Nothing switches by itself.

Both models trail DraftKings' price, so this is about better projections, not a betting edge.

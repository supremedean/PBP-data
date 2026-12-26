# Redesign plan and results

Branch: `redesign`. The site is still plain HTML, CSS and JavaScript with no build step beyond `fetch_and_build.py`.

## The idea

The clock comes first. Every play hangs on a rail at its wall-clock time. A stop of 90 seconds or more breaks the rail in amber, and a stamp we don't trust changes the marker and says why. That rail is the one bold element. Everything else stays quiet.

## Where things went

| Before | Now |
| --- | --- |
| Home | **Today** |
| NBA, NFL, NHL, CFB, CBB, Soccer, Tennis tabs | **Scores**, as a row of chips you can reorder. The last league is remembered. |
| Simulator, Player Props and First TD buttons | **Research**, as a switch at the top. Only the parts that are on show up, and one part alone shows no switch. |
| Magnifier and the header search box | **Search**, with recent searches |
| Live updates, time zone, Import Data, Ingestion Script | Header menu |
| Moon button | Header menu, "Dark mode" |
| Alerts bell | Still in the header, and in the header menu |
| Track record tabs | Still inside each tool, and in the header menu |
| Game, team, player and upcoming game pages | Under Scores |

The four sections have the same names and order at every width: a bottom bar up to 760 px, a top bar above that.

## Tokens (`tokens.css`)

- Page: `--bg --surface --surface-2 --line --rule --ink --muted --accent --action --on --soft`
- Board (dark in both themes): `--board --board-2 --board-line --board-ink --board-muted`
- Meaning: `--now` live or right now only, `--hit` and `--miss` results only, `--warn` clock gaps, flagged stamps and news to check
- Type: Archivo. `--narrow` for clocks, scores and odds, normal width for reading. Sizes `--t1` (12 px) to `--t6` (34 px)
- Space `--s1` to `--s6`, corners `--radius`, smallest tap target `--tap` (48 px)

## Order of work

1. Tokens and theme  2. Navigation  3. Today and Scores  4. Game page and play log  5. Player and upcoming game pages  6. Research  7. Tennis, soccer, team pages and the phone page

## Where I think the brief is off

1. **"Role may have changed" isn't on main.** It exists only on the old branch `props-usage-phase1`. Main has a similar "Check news" flag, so that is what shows. The new design switches to "Role may have changed" by itself if that model is merged.
2. **"Fair -135, needs -120 or better" adds a number.** A fair price is already the break-even price, so asking for -120 builds in a cushion. In your example it works out to about a 5% return. I used 5%, set in one place (`Odds.CUSHION` in `odds.js`). The simulator's "Bet at" is still the plain break-even price, as before.
3. **Not every percentage is a bet.** Hit rates, snap shares, chance to play and track records stay as percentages, because a price there would be misleading.
4. **Today shows the same games twice** (the board, then cards with quarter scores). I kept both because you asked to keep everything, but folded the second list. I'd remove it.

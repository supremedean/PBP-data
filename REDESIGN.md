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

## What was built

- **Shell:** four sections, one header menu, a back button for pages opened inside the site, and dark mode from one token file. The ticker and the frozen Tailwind copy are gone, and no style uses `!important`.
- **Today:** live, coming up and finished games by start time, with the time as the largest thing in each row.
- **Game page:** the score stays at the top, with Plays, Box score and Info below it. The play log hangs on the time rail. Flagged stamps show the reason in the row.
- **Odds:** prices lead and percentages are small, all written by `odds.js`.
- **Player page:** a Current lines card with the fair price, the book's price and how often the line has hit. The numbers come from the props model as it is.
- **Upcoming game page:** odds and simulator first, then injuries, scorers, form and the rest.
- **Player Props and First TD:** redrawn, and still off behind their flags. Filters open as a sheet on phones, and Player Props keeps them in the address.
- **Live updates:** only rows that changed are redrawn, so an open row stays open and the page doesn't jump.

## Brought in from main

These landed on December 25 while the redesign was being built. Both sides were kept, and none of the model or data code was changed.

- First basket and double-double prices on NBA simulator, player and upcoming game pages
- "How they play" team profiles on NFL simulator pages
- The new rule that keeps props the book reprices off the pick lists
- Saved-pick results for first baskets and double-doubles

## Added along the way

- A `#team-…` or `#player-…` address now works when it's shared or opened in a new tab. Before, it landed on the home page.
- Leagues can be reordered by holding on a phone or with the keyboard, not only by dragging a mouse.
- A button in a live game jumps to the newest play.
- Choosing NFL now updates the address. Before, the old address stayed in the bar.

## Tests changed

The buttons moved, so the steps that press them moved too. What they check is the same unless noted.

| Test, run by hand | Change |
| --- | --- |
| `sim/tests/leagues.mjs` | Opens Scores, then picks the league, at both widths |
| `tennis/tests/phone.mjs` | Same, for the Tennis button |
| `sim/tests/live.mjs` | It used to check that nothing was called Today. Now it checks for the four sections and that `#today` opens Today. |
| `sim/tests/props-phone.mjs` | Opens the Filters sheet on phones before picking a league |
| `firsttd/tests/page_check.mjs` | Uses the Research section and its switch, and expects four buttons at the bottom instead of nine |

`sim/tests/alerts.mjs` and `phone/tests/phone.mjs` needed no change.

ESPN can't be reached from where this was built. `sim/tests/alerts.mjs` (its made-up game) and `sim/tests/leagues.mjs` passed in full. `tennis/tests/phone.mjs` passed for the pages that need no ESPN data; its day, match, player and live steps were only read. `sim/tests/live.mjs` stops at its first ESPN game, on the old site too, so its live cards were only read. `phone/tests/phone.mjs` also needs Cloudflare's local runtime and was only read.

## Room left for later

| Later work | Where it goes |
| --- | --- |
| Checked play log and timestamp fixes | The reason line and marker on each play row |
| First-event props | Another part of the Research switch, beside First TD |
| Quarter and half hit rates | The hit rate line on the props board and the player's Current lines |
| Live odds | The book price beside each fair price, and the live card on game pages |
| Phone alerts | The bell and the Alert settings entry in the menu |

## Results

Checked on December 25, 2026 against `main` at `e8a51b7`.

**Timestamps against the old site.** 18 saved games (8 NBA, 4 NFL, 6 NHL) in both time zone modes: 36 views and 12,768 rows, with no differences in time text, order, flags or gaps.

**Timestamps by hand.** ESPN's raw UTC times were converted to Eastern separately and compared with every row on the page. No row was wrong. Flagged rows show a range or "Time unavailable", with the reason and ESPN's own time.

| Game | Rows | Match ESPN's time | Flagged |
| --- | --- | --- | --- |
| NBA, CLE at WSH, final | 471 | 466 | 5 |
| NFL, ATL at PIT, final | 189 | 188 | 1 |
| Live, replayed CLE at WSH plays | 330 | 326 | 4 |

Examples:

| Play | ESPN's raw time | Shown |
| --- | --- | --- |
| NBA opening tip | 2026-12-24T00:10:54Z | 7:10:54 PM EST |
| NBA last play | 2026-12-24T02:27:25Z | 9:27:25 PM EST |
| NBA, flagged | 2026-12-24T00:24:48Z | 7:25:44–7:25:59 PM EST, with the reason |
| NFL | 2026-09-13T17:59:59Z | 1:59:59 PM EDT |
| NFL end of game, flagged | 2026-09-13T20:10:13Z | Time unavailable, with the reason |
| Live | 2026-12-24T01:48:42Z | 8:48:42 PM EST |

**Old links, vault flags and live updates.** 25 old links open the same view and address as before. All 8 mixes of the three flags show and hide the right things. A replayed live update added 30 plays without moving the page or closing an open play.

**Load speed.** Home page, middle of 7 loads, with the processor slowed 4 times and a 1.6 Mbps connection:

| | Old | New |
| --- | --- | --- |
| First paint | 896 ms | 760 ms |
| Page ready | 9,834 ms | 9,580 ms |
| Fully loaded | 9,875 ms | 9,591 ms |

**Tests.** 63 of 63 page tests and 203 of 203 First TD checks pass. Python results are the same as on `main`. Eight simulator tests can't run where this was built because their data can't be downloaded; they pass on GitHub.

**Contrast.** 17 screens in light and dark had no text under 4.5:1. Chart text, menus, disabled controls and team color badges weren't covered.

**Real live game.** After release, Nuggets at Warriors loaded from ESPN's live feed on the published site: 282 plays with no missing times. New plays arriving were only tested with replayed ones.

## Left undone

- After midnight Eastern, a game still being played is listed under Yesterday's games, not Live now. The old site did the same.
- "Role may have changed" waits for the model on `props-usage-phase1`.
- Today still lists its games twice, with the second list folded.
- First basket, double-double and team profile sections were checked with sample games, because no saved game has those numbers yet.
- The phone alerts page has no dark mode. The old one had none either.
- `sim/tests/props-phone.mjs` stops at "simulated games, run", as it does on the old site, so its later steps are untested.

# Play-by-Play Wall-Clock Explorer (GitHub Pages Bundle)

Free static hosting (\$0/month) + twice-daily automated schedule refreshes + built-in **Live 30s** browser polling directly against ESPN's public API.

## Quick Setup (3 Minutes)
1. **Create a Public GitHub repo** (e.g., `pbp-wallclock`).
2. **Upload all files from this folder** (including the hidden `.github/workflows/update-pbp.yml` file — best done via `git push` or GitHub Desktop so `.github/` is included).
3. **Enable GitHub Pages:**
   - Open your repo on GitHub → **Settings → Pages**
   - Under **Build and deployment**, set **Source** to **Deploy from a branch**
   - Select `main` and `/ (root)`, then click **Save**
   - Your site goes live at `https://<your-username>.github.io/pbp-wallclock/`

## Updates
- **Live games (every 30 seconds, free):** Open the menu at the top right and turn on **Live 30s**. Game, team and player pages have the button too. It polls ESPN directly from your browser with zero server cost.
- **Automatic updates (every 4 hours, free):** `.github/workflows/update-pbp.yml` refreshes schedules and odds, saves box scores for finished games, then saves player lines and injuries. GitHub can start these runs late. Click **Actions → Update PBP Data → Run workflow** for an instant refresh.

## Getting around
Four sections, the same at every width: a bar at the bottom on phones and at the top on wider screens.
- **Today**: today's games by status, and links to the tools.
- **Scores**: one league at a time (NBA, NFL, NHL, CFB, CBB, Soccer, Tennis). It opens on the last league used. Hold a league, or drag it with a mouse, to move it. Game, team, player and upcoming game pages sit here.
- **Research**: the Simulator, plus Player Props and First TD when they are turned on.
- **Search**: teams, players and games, with recent searches.

Live updates, time zone, dark mode, alerts and track records are in the menu at the top right. Every address from before the redesign still opens the same page. [`REDESIGN.md`](REDESIGN.md) explains the design.

## Files
- `template.html`: the site. Edit this one. `index.html` is built from it.
- `data/schedule.js`: games, scores and odds, rewritten on each update.
- `data/history/<month>.json`: finished box scores and quarter splits. Only the current month normally changes.
- `data/core.js` and `logs/`: rosters, featured games and season play logs.
- `tokens.css`: every color, text size, space and corner, for light and dark. Change the look here. Yellow (`--now`) is only for live and current time, green and red only for hits and misses. `fonts/` holds Archivo (SIL Open Font License).
- `site.css`: layout and controls for the whole site, built from those tokens. Each tool's own page has its own CSS file.
- `odds.js`: the one place odds are written out, such as "Fair −135, book −110" and "needs −120 or better". `CUSHION` sets how much better than fair a price has to be (5%).
- `props-page.js`, `props-page.css`: the Player Props tab, turned off for now (see The vault). NFL projections come from the simulator's files in `data/sim/`. `props-model.js` makes the NBA projections and those for NFL games without a simulation from the last 36 hours, and reads the DraftKings lines on ESPN.
- `update_props.mjs`: writes `data/props.json` (upcoming lines), `data/injuries.json` and `data/lines/<month>.json` (last listed lines for finished games).
- `test-props.mjs`: replays the season to grade the projections and writes `data/model-report.json`, shown under Track record.
- `sim/`: the NFL simulator, in progress. See `sim/REPORTS.md`. Each upcoming game's page compares it with the odds. `data/sim/` holds its dated copies of lines and injury reports.
- `phone.html`, `phone/`, `sw.js`: the home screen version and phone alerts, a test for now. See [`phone/README.md`](phone/README.md).
- `news/`: headlines, injury lists and roster moves for every league, and the rule for simulating a game again when a player's availability changes. `news/collect.mjs` runs on its own schedule and writes `data/news/`. `news-page.js` draws News & Updates. See [`news/CONTRACT.md`](news/CONTRACT.md).
- `nba/`: the NBA game simulator behind the NBA side of the Simulator tab. `nba/live.py` runs it on its own schedule and writes `data/sim-nba/`. See [`nba/REPORTS.md`](nba/REPORTS.md).
- `oddsdb/`: a database of sportsbook prices and every change to them, for backtests. Built, switched off, and read by nothing yet. Prices stay out of this repo. See [`oddsdb/README.md`](oddsdb/README.md).
- `tennis/`: results, ratings and serve stats behind the Tennis tab, written to `data/tennis/` twice a day. `tennis-page.js` and `tennis-page.css` draw the tab and read live scores from ESPN. The serve stats may not be used commercially. See [`tennis/REPORTS.md`](tennis/REPORTS.md).
- `firsttd/`: the first touchdown model behind the first touchdown odds. See [`firsttd/REPORTS.md`](firsttd/REPORTS.md) for how it works and how well it does. `data/firsttd/` holds its projections, the checked first touchdown of every game since 2016 and the track record. `firsttd-page.js` and `firsttd-page.css` draw the First TD tab (off, see The vault) and the Touchdown scorers section on each simulated game and each upcoming NFL game's page. `.github/workflows/firsttd.yml` updates the data daily, after injury reports and before kickoffs.
- `parlay/`: how player lines move together, behind the Parlay tab (Pair check and the entry builder of up to six legs). `python -m parlay.fit` fits the link between every pair of roles and stats (a quarterback's yards and his first receiver's, say) on 2016 to 2025 from nflverse, and `python -m parlay.test` checks them on this season's saved DraftKings lines, which the fit never saw. Both write `data/parlay/`. `parlay-model.js` does the same sums in the browser, and `parlay-page.js` and `parlay-page.css` draw the tab. Each leg's own chance comes from the simulator's file for that game. `.github/workflows/parlay.yml` refreshes roles, this season's lines and the test each Wednesday. Set `PARLAY_TAB` to `false` in `template.html` and rebuild to turn the tab off.

## The vault
The Player Props tab is turned off but its code, data and grading still run. Set `PLAYER_PROPS` to `true` in `template.html` and rebuild to bring it back. `FIRST_TD_TAB` does the same for the First TD tab.

A tool that is off has no button, link or menu entry anywhere, and its old links open the nearest page that is on. With both off, Research opens the Simulator and shows no switch. Turn one on and the switch at the top of Research appears, along with its links on Today and its track record in the menu.

The prop tracker is turned off but still in `template.html`. Set `PROP_TRACKER` to `true` and rebuild to bring it back. It shows as a Props tab on game pages.

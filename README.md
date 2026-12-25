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
- **Live games (every 30 seconds, free):** Click **Live 30s: Off** in the top bar. It polls ESPN directly from your browser with zero server cost.
- **Automatic updates (every 4 hours, free):** `.github/workflows/update-pbp.yml` refreshes schedules and odds, saves box scores for finished games, then saves player lines and injuries. GitHub can start these runs late. Click **Actions → Update PBP Data → Run workflow** for an instant refresh.

## Files
- `template.html`: the site. Edit this one. `index.html` is built from it.
- `data/schedule.js`: games, scores and odds, rewritten on each update.
- `data/history/<month>.json`: finished box scores and quarter splits. Only the current month normally changes.
- `data/core.js` and `logs/`: rosters, featured games and season play logs.
- `site.css`: colors, type and layout for the whole site, loaded last. Yellow (`--now`) is only for live and current time. `fonts/` holds Archivo (SIL Open Font License).
- `props-page.js`, `props-page.css`: the Player Props tab, turned off for now (see The vault). NFL projections come from the simulator's files in `data/sim/`. `props-model.js` makes the NBA projections and those for NFL games without a simulation from the last 36 hours, and reads the DraftKings lines on ESPN.
- `update_props.mjs`: writes `data/props.json` (upcoming lines), `data/injuries.json` and `data/lines/<month>.json` (last listed lines for finished games).
- `test-props.mjs`: replays the season to grade the projections and writes `data/model-report.json`, shown under Track record.
- `sim/`: the NFL simulator, in progress. See `sim/REPORTS.md`. Each upcoming game's page compares it with the odds. `data/sim/` holds its dated copies of lines and injury reports.
- `phone.html`, `phone/`, `sw.js`: the home screen version and phone alerts, a test for now. See [`phone/README.md`](phone/README.md).
- `nba/`: the NBA game simulator behind the NBA side of the Simulator tab. `nba/live.py` runs it on its own schedule and writes `data/sim-nba/`. See [`nba/REPORTS.md`](nba/REPORTS.md).
- `tennis/`: results, ratings and serve stats behind the Tennis tab, written to `data/tennis/` twice a day. `tennis-page.js` and `tennis-page.css` draw the tab and read live scores from ESPN. The serve stats may not be used commercially. See [`tennis/REPORTS.md`](tennis/REPORTS.md).
- `firsttd/`: the first touchdown model behind the first touchdown odds. See [`firsttd/REPORTS.md`](firsttd/REPORTS.md) for how it works and how well it does. `data/firsttd/` holds its projections, the checked first touchdown of every game since 2016 and the track record. `firsttd-page.js` and `firsttd-page.css` draw the First TD tab (off, see The vault) and the First touchdown section on each simulated game and each upcoming NFL game's page. `.github/workflows/firsttd.yml` updates the data daily, after injury reports and before kickoffs.

## The vault
The Player Props tab is turned off but its code, data and grading still run. Set `PLAYER_PROPS` to `true` in `template.html` and rebuild to bring it back. `FIRST_TD_TAB` does the same for the First TD tab.

The prop tracker is turned off but still in `template.html`. Set `PROP_TRACKER` to `true` and rebuild to bring it back.

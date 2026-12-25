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
- **Automatic updates (every 4 hours, free):** `.github/workflows/update-pbp.yml` refreshes schedules and odds, then saves box scores for finished games. GitHub can start these runs late. Click **Actions → Update PBP Data → Run workflow** for an instant refresh.

## Files
- `template.html`: the site. Edit this one. `index.html` is built from it.
- `data/schedule.js`: games, scores and odds, rewritten on each update.
- `data/history/<month>.json`: finished box scores and quarter splits. Only the current month normally changes.
- `data/core.js` and `logs/`: rosters, featured games and season play logs.

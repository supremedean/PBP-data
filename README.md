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
- **Schedule rebuilds (every 12 hours, free):** Handled automatically by `.github/workflows/update-pbp.yml` (8:00 AM & 8:00 PM EST). Click **Actions → Update PBP Data → Run workflow** anytime for an instant refresh.

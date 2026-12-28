#!/bin/bash
# Starts the nightly copy of the odds database to Google Drive. Run on the Mac that collects. Safe to run again.
#   bash ~/Downloads/start-backup.sh         start (or update) it
#   bash ~/Downloads/start-backup.sh stop    stop it; the copies in Drive stay
# It only reads the odds data and doesn't touch or restart the collector. No password, key or admin rights needed.
set -eu -o pipefail

COMMIT=__COMMIT__
SUM=__SUM__
BASE="$HOME/PlayByPlay"
CODE="$BASE/code/backup-$COMMIT"
STATUS="$HOME/Public/odds-status/backup.json"
JOB=com.playbyplay.backup
PLIST="$HOME/Library/LaunchAgents/$JOB.plist"
PYTHON="$BASE/odds/venv/bin/python"

fail() { echo; echo "Stopped: $1"; echo "Send Claude a screenshot of this window."; exit 1; }
trap 'echo; echo "Something went wrong on line $LINENO. Send Claude a screenshot of this window."' ERR

[ "$(uname -s)" = Darwin ] || fail "this is for a Mac."
[ "$(id -u)" != 0 ] || fail "run it without sudo."
if [ "${1:-}" = stop ]; then
  launchctl bootout "gui/$UID/$JOB" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Stopped. The copies already in Google Drive are still there."
  exit 0
fi
[ -f "$BASE/odds/odds.db" ] && [ -x "$PYTHON" ] || fail "the odds collector isn't on this Mac. Run this on the Mac Mini."
ls -d "$HOME/Library/CloudStorage/GoogleDrive-"*"/My Drive" >/dev/null 2>&1 || fail "Google Drive for desktop isn't set up on this Mac (the Gemini app alone isn't enough)."

echo "1 of 4  Getting the backup program"
mkdir -p "$CODE" "$HOME/Public/odds-status" "$HOME/Library/LaunchAgents"
curl -fsSL --retry 3 -o "$CODE/backup.py" "https://raw.githubusercontent.com/supremedean/PBP-data/$COMMIT/oddsdb/mac/backup.py"
[ "$(shasum -a 256 "$CODE/backup.py" | cut -d' ' -f1)" = "$SUM" ] || fail "the download didn't match its checksum."

echo "2 of 4  Making the first copy (if the Mac asks to use Google Drive, choose Allow)"
"$PYTHON" "$CODE/backup.py" --status "$STATUS" || fail "the first copy didn't finish."

echo "3 of 4  Setting it to run every night at 4:30, and trying it that way once (choose Allow if asked again)"
cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$JOB</string>
    <key>ProgramArguments</key><array><string>$PYTHON</string><string>$CODE/backup.py</string><string>--status</string><string>$STATUS</string></array>
    <key>StartCalendarInterval</key><dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>30</integer></dict>
    <key>ProcessType</key><string>Background</string>
    <key>StandardOutPath</key><string>$HOME/Library/Logs/playbyplay-backup.log</string>
    <key>StandardErrorPath</key><string>$HOME/Library/Logs/playbyplay-backup.log</string>
</dict>
</plist>
PLIST_END
plutil -lint -s "$PLIST"
launchctl bootout "gui/$UID/$JOB" 2>/dev/null || true
for _ in 1 2 3 4 5; do launchctl bootstrap "gui/$UID" "$PLIST" 2>/dev/null && break; sleep 1; done
before=$(cat "$STATUS")
sleep 1
launchctl kickstart "gui/$UID/$JOB"
done_=
for _ in $(seq 1 120); do
  sleep 5
  [ "$(cat "$STATUS")" != "$before" ] && { done_=1; break; }
done
[ -n "$done_" ] || fail "the nightly job didn't finish in ten minutes."
grep -q '"ok": true' "$STATUS" || { cat "$STATUS"; fail "the nightly job couldn't make its copy."; }

echo "4 of 4  Checking that the copy opens"
"$PYTHON" "$CODE/backup.py" restore-check || fail "the copy in Drive didn't open."
echo
echo "Backups are on. In a few minutes, look at drive.google.com for a folder called PlayByPlay backup."
echo "Don't share that folder. You can close this window."

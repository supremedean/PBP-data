#!/bin/bash
# Saves PropLine's past odds on the Mac that collects, and copies them to Google Drive. Run once; safe to run again.
#   bash ~/Downloads/start-history.sh         start (or update) it
#   bash ~/Downloads/start-history.sh stop    stop it; everything saved stays
# It works in the background, and once a day at 6 AM after that, until nothing is missing. It doesn't touch or restart the collector.
# Nothing to type: it uses the PropLine key already in this Mac's Keychain.
set -eu -o pipefail

COMMIT=__COMMIT__
HISTORY_SUM=__HISTORY_SUM__
BACKUP_SUM=__BACKUP_SUM__
BASE="$HOME/PlayByPlay"
CODE="$BASE/code/history-$COMMIT"
STATUS="$HOME/Public/odds-status/history.json"
LOG="$HOME/Library/Logs/playbyplay-history.log"
JOB=com.playbyplay.history
PLIST="$HOME/Library/LaunchAgents/$JOB.plist"
PYTHON="$BASE/odds/venv/bin/python"

fail() { echo; echo "Stopped: $1"; echo "Send Claude a screenshot of this window."; exit 1; }
trap 'echo; echo "Something went wrong on line $LINENO. Send Claude a screenshot of this window."' ERR

[ "$(uname -s)" = Darwin ] || fail "this is for a Mac."
[ "$(id -u)" != 0 ] || fail "run it without sudo."
if [ "${1:-}" = stop ]; then
  launchctl bootout "gui/$UID/$JOB" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Stopped. Everything saved is still here and in Google Drive."
  exit 0
fi
[ -f "$BASE/odds/odds.db" ] && [ -x "$PYTHON" ] || fail "the odds collector isn't on this Mac. Run this on the Mac Mini."
security find-generic-password -s playbyplay-propline >/dev/null 2>&1 || fail "your PropLine key isn't in this Mac's Keychain."

echo "1 of 3  Getting the program"
mkdir -p "$CODE" "$HOME/Public/odds-status" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
for file in history backup; do
  curl -fsSL --retry 3 -o "$CODE/$file.py" "https://raw.githubusercontent.com/supremedean/PBP-data/$COMMIT/oddsdb/mac/$file.py"
done
[ "$(shasum -a 256 "$CODE/history.py" | cut -d' ' -f1)" = "$HISTORY_SUM" ] && [ "$(shasum -a 256 "$CODE/backup.py" | cut -d' ' -f1)" = "$BACKUP_SUM" ] || fail "a download didn't match its checksum."

echo "2 of 3  Starting it (if the Mac asks about playbyplay-propline or Google Drive, choose Always Allow or Allow)"
cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$JOB</string>
    <key>ProgramArguments</key><array><string>$PYTHON</string><string>$CODE/history.py</string><string>--status</string><string>$STATUS</string></array>
    <key>StartCalendarInterval</key><dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>0</integer></dict>
    <key>RunAtLoad</key><true/>
    <key>ProcessType</key><string>Background</string>
    <key>StandardOutPath</key><string>$LOG</string>
    <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST_END
plutil -lint -s "$PLIST"
rm -f "$STATUS"
launchctl bootout "gui/$UID/$JOB" 2>/dev/null || true
loaded=
for _ in 1 2 3 4 5; do launchctl bootstrap "gui/$UID" "$PLIST" 2>/dev/null && { loaded=1; break; }; sleep 1; done
[ -n "$loaded" ] || fail "the Mac didn't accept the background job."

echo "3 of 3  Waiting for the first files (up to ten minutes)"
for _ in $(seq 1 120); do
  sleep 5
  [ -f "$STATUS" ] || continue
  if grep -q '"props"' "$STATUS"; then
    echo
    echo "It works. The rest comes in by itself over the next days. You can close this window."
    exit 0
  fi
  grep -q '"running": false' "$STATUS" && { cat "$STATUS"; fail "nothing was saved."; }
done
fail "no files after ten minutes."

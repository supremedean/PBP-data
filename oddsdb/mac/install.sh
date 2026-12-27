#!/usr/bin/env bash
# Sets up the odds collector as a LaunchAgent for this user. No sudo. Safe to run again.
#   bash oddsdb/mac/install.sh            the database goes to ~/PlayByPlay/odds, or $PBP_ODDS_HOME
set -euo pipefail

[ "$(uname -s)" = "Darwin" ] || { echo "This installer is for macOS." >&2; exit 1; }
[ "$(id -u)" != "0" ] || { echo "Run it as yourself, not with sudo." >&2; exit 1; }

LABEL=com.playbyplay.odds
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
DATA="${PBP_ODDS_HOME:-$HOME/PlayByPlay/odds}"
DATA="${DATA/#\~/$HOME}"
LOGS="$HOME/Library/Logs"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

# An unplugged drive must not be replaced by a folder of the same name.
case "$DATA" in
    /Volumes/*) VOLUME="/Volumes/$(echo "$DATA" | cut -d/ -f3)"
                [ -d "$VOLUME" ] || { echo "$VOLUME isn't connected." >&2; exit 1; } ;;
esac

PYTHON=""
for name in python3.14 python3.13 python3.12 python3.11 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    found="$(command -v "$name" 2>/dev/null)" || continue
    if "$found" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then PYTHON="$found"; break; fi
done
[ -n "$PYTHON" ] || { echo "Python 3.11 or newer is needed (python.org, or: brew install python)." >&2; exit 1; }

mkdir -p "$DATA" "$LOGS" "$HOME/Library/LaunchAgents"
[ -x "$DATA/venv/bin/python" ] || "$PYTHON" -m venv "$DATA/venv"
"$DATA/venv/bin/python" -m pip install --quiet --upgrade pip polars tzdata scipy numpy xlsxwriter

escape() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/[\\&|]/\\&/g'; }
sed -e "s|@PYTHON@|$(escape "$DATA/venv/bin/python")|g" -e "s|@HOME@|$(escape "$DATA")|g" \
    -e "s|@REPO@|$(escape "$REPO")|g" -e "s|@LOGS@|$(escape "$LOGS")|g" "$HERE/$LABEL.plist.template" > "$PLIST"
plutil -lint -s "$PLIST"

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
for _ in 1 2 3 4 5; do
    launchctl bootstrap "gui/$UID" "$PLIST" 2>/dev/null && break
    sleep 1
done
launchctl print "gui/$UID/$LABEL" >/dev/null || { echo "launchd didn't load $PLIST" >&2; exit 1; }

cat <<DONE

Installed. It stays off until both of these are done:

1. Store your PropLine key yourself (it asks for the key; this script never sees it):
       security add-generic-password -a "\$USER" -s playbyplay-propline -w
   Only if config.json names The Odds API, as "source" or "fallback", store its key as playbyplay-odds-api.
2. Set "enabled": true in
       $DATA/config.json
   then start it again:
       launchctl kickstart -k gui/$UID/$LABEL

Check on it:  cd "$REPO" && "$DATA/venv/bin/python" -m oddsdb.health --home "$DATA"
Log:          $LOGS/playbyplay-odds.log and $DATA/logs/

To have the Mac start again by itself after a power cut, run this once yourself:
       sudo pmset -a autorestart 1
DONE

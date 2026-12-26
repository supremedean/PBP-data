#!/usr/bin/env bash
# Stops the collector and removes its LaunchAgent. The database, settings and key are left where they are.
set -euo pipefail

[ "$(uname -s)" = "Darwin" ] || { echo "This is for macOS." >&2; exit 1; }
LABEL=com.playbyplay.odds
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "Removed. Your data stays in ${PBP_ODDS_HOME:-$HOME/PlayByPlay/odds}."
echo 'To delete a key too: security delete-generic-password -s playbyplay-propline (or playbyplay-odds-api)'

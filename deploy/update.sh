#!/usr/bin/env bash
# Pulls the latest main from GitHub and restarts the studio.
# Run by cron every 2 minutes. Skips the restart while a render/upload is running.
set -euo pipefail
APP=/opt/faceless
G() { runuser -u yaas -- git -C "$APP" "$@"; }

G fetch -q origin main
OLD=$(G rev-parse HEAD)
NEW=$(G rev-parse origin/main)
[ "$OLD" = "$NEW" ] && exit 0

BUSY=$(curl -fsS --max-time 5 http://127.0.0.1:7070/internal/busy 2>/dev/null || true)
if [[ "$BUSY" == *'"busy":true'* ]]; then
  echo "$(date -Is) update $NEW waiting: a render is running"
  exit 0
fi

G reset -q --hard origin/main
if ! G diff --quiet "$OLD" "$NEW" -- requirements.txt; then
  runuser -u yaas -- "$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"
fi
systemctl restart yaas
echo "$(date -Is) updated $OLD -> $NEW"

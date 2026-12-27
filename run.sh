#!/bin/bash
# Runs one betting command with the saved key and keeps a log. Used by the Mac schedule.
cd "$(dirname "$0")" || exit 1
[ -f .env ] && { set -a; . ./.env; set +a; }
mkdir -p logs
{ echo "== $(date)"; .venv/bin/betting "$@"; } >> "logs/$1.log" 2>&1

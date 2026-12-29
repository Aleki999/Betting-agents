#!/bin/bash
# Runs one betting command with the saved key and keeps a log. Used by the Mac schedule.
cd "$(dirname "$0")" || exit 1
[ -f .env ] && { set -a; . ./.env; set +a; }
mkdir -p logs
name=$1
# Five runs a day for NHL and NFL, each covering the games until the next one.
[ "$name" = research ] && set -- picks --hours 3.5 --skip soccer --skip lol --skip cs2
{ echo "== $(date)"; .venv/bin/betting "$@"; } >> "logs/$name.log" 2>&1

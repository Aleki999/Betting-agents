#!/bin/bash
# Installs the agents on a Mac and runs them every day. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")"
here=$(pwd)
fail() { echo "$1" >&2; exit 1; }

[ "$(uname)" = Darwin ] || fail "This script is for a Mac."
case "$here/" in "$HOME"/Documents/*|"$HOME"/Desktop/*|"$HOME"/Downloads/*|"$HOME"/Library/*)
  fail "macOS blocks scheduled jobs from this folder. Move it straight into your home folder and run this again.";;
esac

python=
for p in python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v $p >/dev/null && $p -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    python=$p; break
  fi
done
[ -n "$python" ] || fail "Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/ and run this again."

echo "Installing..."
[ -d .venv ] || $python -m venv .venv
.venv/bin/python -m pip install -q -e .

if ! grep -q '^ODDS_API_KEY=.' .env 2>/dev/null; then
  echo "Paste your key from https://the-odds-api.com (it stays hidden), then press Enter."
  echo "Or just press Enter to skip sportsbook prices for now."
  read -rs key || true
  if [ -n "${key:-}" ]; then
    (umask 077; printf 'ODDS_API_KEY=%q\n' "$key" >> .env)
    chmod 600 .env
  fi
fi

echo "Downloading past games. The first time can take 30 minutes or more; keep the Mac plugged in."
caffeinate -i .venv/bin/betting backfill

.venv/bin/python - "$here" "$HOME/Library/LaunchAgents" <<'PY'
import plistlib, sys
from pathlib import Path
here, folder = Path(sys.argv[1]), Path(sys.argv[2])
folder.mkdir(parents=True, exist_ok=True)
jobs = {
    "settle": (["settle"], [{"Hour": 6, "Minute": 10}]),
    "picks": (["picks", "--no-research"], [{"Hour": 10, "Minute": 10}]),
    "compare": (["compare"], [{"Hour": 17, "Minute": 10}]),
    "snapshot": (["snapshot"], [{"Minute": 0}, {"Minute": 30}]),
}
for name, (args, times) in jobs.items():
    label = f"betting-agents.{name}"
    (folder / f"{label}.plist").write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": ["/bin/bash", str(here / "run.sh"), *args],
        "StartCalendarInterval": times}))
PY
for name in settle picks compare snapshot; do
  launchctl bootout "gui/$(id -u)/betting-agents.$name" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/betting-agents.$name.plist"
done

echo "Done. Pick sheets appear in $here/reports, book comparisons in $here/logs/compare.log"

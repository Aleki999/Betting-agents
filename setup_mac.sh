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

if ! grep -q '^ANTHROPIC_API_KEY=.' .env 2>/dev/null; then
  echo "Optional: AI research on NHL and NFL games. It is paid per game, up to 2 US dollars a day unless you change the limit."
  echo "Paste a Claude API key from https://platform.claude.com (it stays hidden), or press Enter to skip."
  read -rs key || true
  if [ -n "${key:-}" ]; then
    (umask 077; printf 'ANTHROPIC_API_KEY=%q\n' "$key" >> .env)
    chmod 600 .env
  fi
fi
research=
grep -q '^ANTHROPIC_API_KEY=.' .env 2>/dev/null && research=yes

echo "Downloading past games. The first time can take 30 minutes or more; keep the Mac plugged in."
caffeinate -i .venv/bin/betting backfill

.venv/bin/python - "$here" "$HOME/Library/LaunchAgents" "$research" <<'PY'
import plistlib, sys
from pathlib import Path
here, folder = Path(sys.argv[1]), Path(sys.argv[2])
research = sys.argv[3]
folder.mkdir(parents=True, exist_ok=True)
jobs = {
    "settle": (["settle"], [{"Hour": 6, "Minute": 10}]),
    "picks": (["picks", "--no-research"] + (["--skip", "nhl", "--skip", "nfl"] if research else []), [{"Hour": 10, "Minute": 10}]),
    "compare": (["compare"], [{"Hour": 17, "Minute": 10}]),
    "snapshot": (["snapshot"], [{"Minute": 0}, {"Minute": 30}]),
}
if research:  # NHL and NFL picks wait until starters are usually known
    jobs["research"] = ([], [{"Hour": h, "Minute": 40} for h in (8, 11, 14, 17, 20)])
else:
    (folder / "betting-agents.research.plist").unlink(missing_ok=True)
jobs["app"] = ([], None)
for name, (args, times) in jobs.items():
    args = args or [name]
    when = {"StartCalendarInterval": times} if times else {"RunAtLoad": True, "KeepAlive": True}
    label = f"betting-agents.{name}"
    (folder / f"{label}.plist").write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": ["/bin/bash", str(here / "run.sh"), *args], **when}))
PY
for name in settle picks compare snapshot research app; do
  launchctl bootout "gui/$(id -u)/betting-agents.$name" 2>/dev/null || true
  plist="$HOME/Library/LaunchAgents/betting-agents.$name.plist"
  [ ! -f "$plist" ] || launchctl bootstrap "gui/$(id -u)" "$plist"
done

echo "Done. Open the app in your browser: http://localhost:8765"
echo "Pick sheets also appear in $here/reports, book comparisons in $here/logs/compare.log"

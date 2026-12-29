#!/bin/bash
# Stops the daily schedule. Keeps your key and all records.
for name in settle picks compare snapshot research app; do
  launchctl bootout "gui/$(id -u)/betting-agents.$name" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/betting-agents.$name.plist"
done
echo "Schedule removed."

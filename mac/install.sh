#!/bin/bash
# Starts the news job on this Mac every 30 minutes (at 5 and 35 past), and once at log-in.
# Run again after changing it. To stop it for good:  bash mac/install.sh remove
set -euo pipefail
label=com.cartonyx.news
plist="$HOME/Library/LaunchAgents/$label.plist"
home="$HOME/finterra-work/news-job"
here="$(cd "$(dirname "$0")" && pwd)"
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
if [ "${1:-}" = remove ]; then rm -f "$plist"; echo "The news job is off"; exit 0; fi
python=""
for p in /usr/local/bin/python3 /opt/homebrew/bin/python3 "$HOME/finterra-work/venv/bin/python"; do
  if [ -x "$p" ] && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then python="$p"; break; fi
done
[ -n "$python" ] || { echo "Python 3.10 or newer is missing"; exit 1; }
mkdir -p "$home" "$HOME/Library/LaunchAgents"
# StartCalendarInterval, not StartInterval: times missed while asleep become one run on waking.
cat > "$plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>$python</string><string>$here/refresh_news.py</string></array>
  <key>StartCalendarInterval</key><array>
    <dict><key>Minute</key><integer>5</integer></dict>
    <dict><key>Minute</key><integer>35</integer></dict>
  </array>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><true/>
  <key>Nice</key><integer>10</integer>
  <key>StandardOutPath</key><string>$home/news.log</string>
  <key>StandardErrorPath</key><string>$home/news.log</string>
</dict></plist>
P
plutil -lint "$plist"
# After a bootout macOS can need a moment before it takes the job again.
for i in 1 2 3 4 5; do launchctl bootstrap "gui/$(id -u)" "$plist" && break; [ "$i" = 5 ] && exit 1; sleep 2; done
echo "The news job is on: 5 and 35 minutes past every hour"

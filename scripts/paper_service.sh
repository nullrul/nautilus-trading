#!/usr/bin/env bash
# Turn the paper service on or off on this Mac. Run it yourself; nothing else starts it.
#
#   scripts/paper_service.sh on       install and start (survives reboots, restarts if it crashes)
#   scripts/paper_service.sh off      kill switch, stop, remove
#   scripts/paper_service.sh status   is it running, and what did it last do
#
# Pots trade only while their row in the Notion table Pot proposals says Approved. Read access: put
# a Notion integration token (connected to that table) in ~/.config/agent-trader/notion-token, chmod 600.
# Paper account only. IB Gateway must be running, logged in to the paper account, API on port 4002.
set -euo pipefail

LABEL="com.agent-trader.paper"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
STATE="$ROOT/nautilus/.service-state"
POTS="$ROOT/nautilus/.pots-state"
LOG="$STATE/service.log"
UV="$(command -v uv || true)"

case "${1:-}" in
  on)
    [ -n "$UV" ] || { echo "uv is not installed"; exit 1; }
    mkdir -p "$STATE" "$HOME/Library/LaunchAgents"
    rm -f "$STATE/KILL" "$STATE/HALT" "$POTS/Base-001/KILL" "$POTS/Trend-001/KILL"
    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$UV</string><string>run</string><string>python</string>
    <string>-m</string><string>nautilus_trading.pipeline.service</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT/nautilus</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "paper service on. Log: $LOG"
    ;;
  off)
    mkdir -p "$STATE"
    touch "$STATE/KILL"
    mkdir -p "$POTS/Base-001" "$POTS/Trend-001"
    touch "$POTS/Base-001/KILL" "$POTS/Trend-001/KILL"
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "paper service off. The KILL file stays, so nothing can place an order until 'on'."
    ;;
  status)
    launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 && echo "running" || echo "not running"
    [ -f "$STATE/KILL" ] && echo "KILL file present"
    [ -f "$STATE/HALT" ] && echo "HALT: $(cat "$STATE/HALT")"
    [ -f "$LOG" ] && tail -n 5 "$LOG"
    ;;
  *)
    echo "usage: $0 on|off|status"; exit 2 ;;
esac

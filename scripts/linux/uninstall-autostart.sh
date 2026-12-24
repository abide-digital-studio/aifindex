#!/usr/bin/env bash
# 移除 Linux 開機自動啟動（不會刪除索引資料庫與設定檔）
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/app.sh
. "$REPO/scripts/app.sh"
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$APP.service"
if [ -f "$UNIT" ]; then
  systemctl --user disable --now $APP.service 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload 2>/dev/null || true
fi
if command -v crontab >/dev/null 2>&1 && crontab -l 2>/dev/null | grep -q "# $APP-autostart"; then
  crontab -l | grep -v "# $APP-autostart" | crontab -
fi
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$APP.desktop"
# 停掉還在背景的監聽程式：只停鎖定檔記下的那一個，而且先確認它真的是本程式
PY="$REPO/.venv/bin/python"
if [ -x "$PY" ]; then
  LOCK="$("$PY" -m "$APP" config --print lock)"
  PID="$(tr -dc '0-9' < "$LOCK" 2>/dev/null || true)"
  if [ -n "$PID" ] && ps -p "$PID" -o args= 2>/dev/null | grep -qF -- "-m $APP watch"; then
    kill "$PID"
  fi
fi
echo "[$APP] 已移除開機自動啟動並停止背景監聽。索引資料仍保留。"

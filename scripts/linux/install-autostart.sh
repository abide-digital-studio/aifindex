#!/usr/bin/env bash
# ============================================================
#  開機自動啟動（Linux）
#  優先使用 systemd 使用者服務；沒有 systemd 時改用 crontab @reboot，
#  再不行則使用桌面環境的 XDG 自動啟動。
#  執行：./scripts/linux/install-autostart.sh
#  移除：./scripts/linux/uninstall-autostart.sh
# ============================================================
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/app.sh
. "$REPO/scripts/app.sh"

if [ "$(uname -s)" != "Linux" ]; then
  echo "[$APP] 這個腳本只適用 Linux；macOS 請用 scripts/macos/install-autostart.sh"
  exit 1
fi

SERVICE="$APP.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
MARK="# $APP-autostart"

# 還沒安裝或還沒選資料夾：先完成第一次設定
if [ ! -x "$REPO/.venv/bin/python" ] || ! "$REPO/.venv/bin/python" -m "$APP" config --check; then
  echo "[$APP] 先完成第一次設定…"
  "$REPO/start.sh" --once
fi
PY="$REPO/.venv/bin/python"
if ! "$PY" -m "$APP" config --check; then
  echo "[$APP] 還沒有選資料夾，沒有設定開機自動啟動。"
  exit 1
fi

check_inotify() {
  local f=/proc/sys/fs/inotify/max_user_watches
  [ -r "$f" ] || return 0
  local n
  n="$(cat "$f")"
  if [ "$n" -lt 524288 ]; then
    cat <<MSG

[$APP] 提醒：目前 inotify 監聽上限為 ${n}，資料夾很多時可能不夠，程式會自動降級為每小時校正。
  建議提高上限（需要 sudo，只要做一次）：
    echo fs.inotify.max_user_watches=524288 | sudo tee /etc/sysctl.d/90-$APP.conf
    sudo sysctl --system
MSG
  fi
}

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  mkdir -p "$UNIT_DIR"
  # systemd 會把 % 當成變數，路徑中的 % 要寫成 %%
  S_REPO="${REPO//%/%%}"
  S_PY="${PY//%/%%}"
  cat > "$UNIT_DIR/$SERVICE" <<UNIT
[Unit]
Description=$APP local file index watcher (SQLite + FTS5)
After=default.target

[Service]
Type=simple
WorkingDirectory=$S_REPO
ExecStart="$S_PY" -m $APP watch
Restart=on-failure
RestartSec=30
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONUTF8=1
Nice=10
IOSchedulingClass=idle

[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE"
  cat <<MSG

[$APP] 已設定 systemd 使用者服務，現在已在背景監聽。
  狀態：  systemctl --user status $APP
  紀錄：  journalctl --user -u $APP -f
  重啟：  systemctl --user restart $APP
  （選用）登出後也持續執行：sudo loginctl enable-linger ${USER:-$(id -un)}
MSG
elif command -v crontab >/dev/null 2>&1; then
  LOG="$("$PY" -m "$APP" config --print data-dir)/$APP.log"
  LINE="@reboot cd \"$REPO\" && PYTHONUNBUFFERED=1 \"$PY\" -m $APP watch >> \"$LOG\" 2>&1 $MARK"
  { crontab -l 2>/dev/null | grep -v "$MARK" || true; echo "$LINE"; } | crontab -
  nohup "$PY" -m $APP watch >> "$LOG" 2>&1 &
  cat <<MSG

[$APP] 系統沒有 systemd 使用者服務，已改用 crontab @reboot，並已在背景啟動。
  紀錄：tail -f "$LOG"
MSG
else
  AUTO_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
  mkdir -p "$AUTO_DIR"
  cat > "$AUTO_DIR/$APP.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$APP file index
Comment=$APP local file index watcher
Exec=sh -c 'cd "$REPO" && "$PY" -m $APP watch'
Terminal=false
X-GNOME-Autostart-enabled=true
DESKTOP
  cat <<MSG

[$APP] 已加入桌面自動啟動（$AUTO_DIR/$APP.desktop），下次登入桌面時生效。
  現在要先啟動可執行：$REPO/start.sh
MSG
fi

check_inotify
echo
echo "設定自動啟動後，不需要再開 start.sh 監聽；想手動補掃一次：$REPO/.venv/bin/$APP scan"

#!/usr/bin/env bash
# ============================================================
#  開機自動啟動（macOS，launchd LaunchAgent）
#  登入後自動在背景監聽檔案變動，程式意外結束會自動重啟。
#  執行：./scripts/macos/install-autostart.sh
#  移除：./scripts/macos/uninstall-autostart.sh
# ============================================================
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/app.sh
. "$REPO/scripts/app.sh"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "[$APP] 這個腳本只適用 macOS；Linux 請用 scripts/linux/install-autostart.sh"
  exit 1
fi

LABEL="$APP_VENDOR.$APP"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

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
# 紀錄檔放在資料庫那個資料夾，只有自己讀得到
LOG="$("$PY" -m "$APP" config --print data-dir)/$APP.log"

xml_escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' <<<"$1"; }

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml_escape "$PY")</string>
    <string>-m</string>
    <string>$(xml_escape "$APP")</string>
    <string>watch</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$(xml_escape "$REPO")</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONUNBUFFERED</key>
    <string>1</string>
    <key>PYTHONUTF8</key>
    <string>1</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>30</integer>
  <key>ProcessType</key>
  <string>Background</string>
  <key>LowPriorityIO</key>
  <true/>
  <key>Nice</key>
  <integer>10</integer>
  <key>StandardOutPath</key>
  <string>$(xml_escape "$LOG")</string>
  <key>StandardErrorPath</key>
  <string>$(xml_escape "$LOG")</string>
</dict>
</plist>
PLIST

plutil -lint "$PLIST" >/dev/null
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl enable "$DOMAIN/$LABEL"

cat <<MSG

[$APP] 已設定開機自動啟動，現在已在背景監聽。
  設定檔：$PLIST
  紀錄檔：tail -f "$LOG"
  狀態：  launchctl print $DOMAIN/$LABEL | grep -E 'state|pid'

macOS 可能擋住背景程式讀取「文件」「桌面」「下載」。紀錄檔顯示很多「略過」時：
  1. 建議把要索引的資料夾放在這三個位置以外，例如 ~/Work，再改設定檔的 roots。
  2. 或不用自動啟動，改用終端機執行 start.sh。
不建議把 Python 加進「完整磁碟取用權限」：其他用同一個 Python 的程式也可能拿到權限。

設定自動啟動後，不需要再開 start.sh 或 start.command。
想手動補掃一次：$REPO/.venv/bin/$APP scan
MSG

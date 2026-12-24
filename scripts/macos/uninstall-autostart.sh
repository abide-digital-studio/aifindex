#!/usr/bin/env bash
# 移除 macOS 開機自動啟動（不會刪除索引資料庫與設定檔）
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/app.sh
. "$REPO/scripts/app.sh"
LABEL="$APP_VENDOR.$APP"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$PLIST"
echo "[$APP] 已移除開機自動啟動。索引資料仍保留，要重新啟用請執行 scripts/macos/install-autostart.sh"

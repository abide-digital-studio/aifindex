#!/usr/bin/env bash
# macOS：在 Finder 雙擊這個檔案即可啟動（等同在終端機執行 ./start.sh）。
# 出現「無法打開」時：到「系統設定 → 隱私權與安全性」，按「強制打開」。或直接用終端機執行 ./start.sh。
cd "$(dirname "$0")" || exit 1
chmod +x ./start.sh 2>/dev/null || true
./start.sh "$@"
status=$?
echo
read -n 1 -s -r -p "按任意鍵關閉視窗…"
echo
exit $status

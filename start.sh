#!/usr/bin/env bash
# ============================================================
#  啟動（macOS／Linux）
#  第一次：建立虛擬環境 → 安裝 → 問你要索引哪個資料夾 → 掃描
#  之後：只更新有變動的檔案 → 持續監聽（Ctrl+C 結束）
#  參數：./start.sh --once          只掃描一次，不持續監聽
#        ./start.sh --root 資料夾   第一次執行時直接指定資料夾，不詢問
#  macOS 也可以在 Finder 雙擊 start.command
#  開機自動啟動：scripts/macos/install-autostart.sh、scripts/linux/install-autostart.sh
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=scripts/app.sh
. scripts/app.sh

OS="$(uname -s)"

python_hint() {
  echo "[$APP] 找不到 Python 3.11 以上版本。"
  case "$OS" in
    Darwin)
      echo "  macOS 內建的 python3 通常是 3.9，請另外安裝："
      echo "    brew install python@3.12        # 使用 Homebrew"
      echo "    或到 https://www.python.org/downloads/macos/ 下載安裝檔" ;;
    Linux)
      echo "  請用套件管理員安裝，例如："
      echo "    Ubuntu／Debian：sudo apt install python3 python3-venv"
      echo "    Fedora：        sudo dnf install python3"
      echo "    Arch：          sudo pacman -S python" ;;
    *)
      echo "  請到 https://www.python.org/downloads/ 下載安裝" ;;
  esac
  echo "  已安裝在其他位置的話：PYTHON=/path/to/python3 ./start.sh"
}

pick_python() {
  local c
  for c in "${PYTHON:-}" python3.14 python3.13 python3.12 python3.11 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    [ -n "$c" ] || continue
    command -v "$c" >/dev/null 2>&1 || continue
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$c"
      return 0
    fi
  done
  return 1
}

venv_ok() {
  [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null
}

if ! venv_ok; then
  if ! PY="$(pick_python)"; then
    python_hint
    exit 1
  fi
  echo "[$APP] 建立虛擬環境（$("$PY" -V)）…"
  rm -rf .venv
  if ! "$PY" -m venv .venv; then
    echo "[$APP] 建立虛擬環境失敗。"
    if [ "$OS" = "Linux" ]; then
      ver="$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
      echo "  Ubuntu／Debian 需要另外安裝 venv 套件：sudo apt install python${ver}-venv"
    fi
    exit 1
  fi
fi

if [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ] || [ constraints.txt -nt .venv/.installed ]; then
  echo "[$APP] 安裝相依套件…"
  .venv/bin/python -m pip install -q --disable-pip-version-check -c constraints.txt -e .
  touch .venv/.installed
fi

exec .venv/bin/python -m "$APP" start "$@"

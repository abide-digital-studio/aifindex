"""專案名稱和由它衍生的設定，集中在這裡。

設定資料夾、環境變數、MCP 名稱都從 APP_NAME 算出來。shell 腳本用的名稱在 scripts/app.sh。
其他要一起改的地方見 AGENTS.md「專案名稱」。
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys

APP_NAME = __package__ or "aifindex"
ENV_PREFIX = APP_NAME.upper().replace("-", "_")


def env(name: str) -> str | None:
    """讀取本專案的環境變數，例如 env("HOME") 讀的是 AIFINDEX_HOME。"""
    return os.environ.get(f"{ENV_PREFIX}_{name}")


def executable() -> str:
    """優先使用目前 Python 環境（例如 start 腳本建立的 .venv）裡的執行檔，回傳完整路徑。"""
    name = APP_NAME + (".exe" if sys.platform == "win32" else "")
    sibling = os.path.join(os.path.dirname(sys.executable), name)
    exe = sibling if os.path.exists(sibling) else (shutil.which(APP_NAME) or sibling)
    return os.path.abspath(exe).replace("\\", "/")


def shell_join(args: list[str]) -> str:
    """組成可以直接貼到終端機的指令，路徑有空格也能用。"""
    if sys.platform == "win32":
        return subprocess.list2cmdline(args)
    return shlex.join(args)


def command_hint(*args: str) -> str:
    """給使用者看的完整指令，照著貼就能執行。"""
    return shell_join([executable(), *args])

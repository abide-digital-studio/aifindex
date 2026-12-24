"""第一次執行：問使用者要索引哪個資料夾、要不要存文字檔開頭。

原則：沒有預設範圍，直接按 Enter 就結束，不掃描；不存內容是預設值。
"""

from __future__ import annotations

import os
import re
import sys

from .config import blocked_part, write_config
from .paths import is_broad, norm_path, real_path

YES = ("y", "yes", "是", "要", "好")


class SetupCancelled(Exception):
    """使用者沒有選資料夾，結束，不掃描。"""


def clean_input(raw: str) -> str:
    """整理貼上或拖進視窗的路徑：去掉引號，macOS／Linux 另外還原 \\空格。"""
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    return s if sys.platform == "win32" else re.sub(r"\\(.)", r"\1", s)


def check_root(raw: str) -> str:
    """確認資料夾可以用，回傳真實路徑；不能用就丟出 ValueError。"""
    if not raw.strip():
        raise ValueError("沒有寫資料夾")
    p = real_path(raw)
    if not os.path.isdir(p):
        raise ValueError(f"找不到這個資料夾：{norm_path(raw)}")
    blocked = blocked_part(p)
    if blocked:
        raise ValueError(f"「{blocked}」是隱藏或系統資料夾，常放登入資料，不能索引")
    return p


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SetupCancelled from None


def ask_root() -> str:
    print("要索引哪個資料夾？請只選工作資料夾，不要選放密碼、客戶資料或個人資料的地方。")
    print("輸入路徑，或把資料夾拖進這個視窗。直接按 Enter 就結束，不會掃描。")
    while True:
        raw = _ask("資料夾：")
        if not raw:
            raise SetupCancelled
        try:
            p = check_root(clean_input(raw))
        except ValueError as e:
            print(f"{e}。請再輸入一次。")
            continue
        if is_broad(p):
            print(f"「{p}」的範圍很大，可能包含私人檔案。建議改選裡面的工作資料夾。")
            if _ask("確定要索引這整個範圍嗎？[y/N] ").lower() not in YES:
                continue
        return p


def ask_store_summary() -> bool:
    print("\n要不要存文字檔的開頭約 400 字？存了可以用內容找檔案，但你接上的 AI 看得到這些文字。")
    return _ask("要存嗎？直接按 Enter 就是不要。[y/N] ").lower() in YES


def run(cfg_path: str | os.PathLike, roots: list[str] | None = None, store_summary: bool = False,
        allow_broad: bool = False) -> str:
    """建立設定檔，回傳它的位置。有給 roots 就不問問題（給腳本用）。"""
    if roots:
        chosen = [check_root(r) for r in roots]
        broad = next((r for r in chosen if is_broad(r)), None)
        if broad and not allow_broad:
            raise ValueError(f"「{broad}」的範圍很大，可能包含私人檔案。建議改選工作資料夾；確定要的話加上 --allow-broad")
    else:
        if not sys.stdin or not sys.stdin.isatty():
            raise ValueError("還沒有選資料夾。請在終端機執行，或加上 --root 資料夾")
        chosen = [ask_root()]
        store_summary = ask_store_summary()
    return str(write_config(chosen, store_summary, cfg_path))

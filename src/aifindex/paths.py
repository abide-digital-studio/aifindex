"""路徑正規化：統一用 / 分隔，Windows 與 macOS 一致。"""

from __future__ import annotations

import os
import sys


def norm_path(p: str | os.PathLike) -> str:
    s = os.path.abspath(os.path.expanduser(os.fspath(p))).replace("\\", "/")
    # 保留根目錄的斜線（"/" 或 "C:/"），其餘去掉尾端斜線
    if len(s) > 1 and s.endswith("/") and not (len(s) == 3 and s[1] == ":"):
        s = s.rstrip("/")
    return s


def real_path(p: str | os.PathLike) -> str:
    """解開捷徑（符號連結）後的真實路徑。macOS 另外換成硬碟上實際的大小寫，才能和監聽事件對得上。"""
    s = os.path.realpath(norm_path(p))
    if sys.platform == "darwin":
        import fcntl

        f_getpath, o_evtonly = 50, 0x8000
        try:
            fd = os.open(s, o_evtonly | os.O_CLOEXEC | os.O_NONBLOCK)
            try:
                s = os.fsdecode(fcntl.fcntl(fd, f_getpath, b"\0" * 1024).split(b"\0", 1)[0]) or s
            finally:
                os.close(fd)
        except OSError:
            pass
    return norm_path(s)


def is_linked(path: str) -> bool:
    """路徑本身或中間任何一層是捷徑。"""
    return norm_path(os.path.realpath(path)) != path


def under(path: str, prefix: str) -> bool:
    """path 是否等於 prefix 或位於 prefix 底下。"""
    if path == prefix:
        return True
    base = prefix if prefix.endswith("/") else prefix + "/"
    return path.startswith(base)


def prefix_range(prefix: str) -> tuple[str, str]:
    """回傳 (lo, hi)，讓 `path >= lo AND path < hi` 等同「位於 prefix 底下」。
    '/' 是 0x2F，下一個字元 '0' 是 0x30，可以用索引範圍查詢，不必處理 LIKE 跳脫。"""
    base = prefix.rstrip("/")
    return base + "/", base + "0"


def find_root(path: str, roots: list[str]) -> str | None:
    """找出包含 path 的最長根目錄。"""
    best = None
    for r in roots:
        if under(path, r) and (best is None or len(r) > len(best)):
            best = r
    return best


def rel_and_project(path: str, root: str) -> tuple[str, str]:
    rel = path[len(root):].lstrip("/") if path != root else os.path.basename(path)
    project = rel.split("/", 1)[0] if "/" in rel else ""
    return rel, project


def is_broad(path: str) -> bool:
    """家目錄（或它的上層）、整顆磁碟：範圍太大，要使用者再確認一次。"""
    home = real_path("~")
    return under(home, path) or path in ("/Volumes", "/mnt", "/media") or os.path.ismount(path)

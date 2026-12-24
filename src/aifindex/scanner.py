"""掃描檔案系統並寫入索引（建立／更新／刪除）。

全量掃描與增量掃描是同一個流程：比對資料庫內的 mtime 與 size，
只更新有變動的檔案，並刪除已不存在的檔案。
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

from .config import Config
from .db import get_meta, scrub, set_meta, vacuum
from .paths import find_root, is_linked, norm_path, prefix_range, rel_and_project, under
from .sensitive import (EXCLUDE_DIRS, EXCLUDE_FILES, RULES_VERSION, compile_patterns, fold, is_hidden, is_secret_document,
                        looks_sensitive)

BATCH_SIZE = 500

# Windows：雲端佔位檔（OneDrive／Google Drive 未下載）
_WIN_RECALL_ON_DATA_ACCESS = 0x00400000
_WIN_RECALL_ON_OPEN = 0x00040000
_WIN_OFFLINE = 0x00001000
# macOS：SF_DATALESS（iCloud 等未下載檔案）
_MAC_SF_DATALESS = 0x40000000


@dataclass
class ScanStats:
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    errors: int = 0
    seconds: float = 0.0
    roots: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def install_dirs() -> list[str]:
    """本程式自己的資料夾。使用者搜尋時不需要看到它的程式檔。"""
    pkg = os.path.dirname(os.path.realpath(__file__))
    repo = os.path.dirname(os.path.dirname(pkg))
    dirs = [repo if os.path.isfile(os.path.join(repo, "pyproject.toml")) else pkg]
    if sys.prefix != sys.base_prefix:
        dirs.append(os.path.realpath(sys.prefix))
    return [norm_path(d) for d in dirs]


class PathFilter:
    """決定哪些檔案不進索引。內建清單一定有效，設定檔的清單加在後面。"""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.dirs = compile_patterns([*EXCLUDE_DIRS, *cfg.exclude_dirs])
        self.files = compile_patterns([*EXCLUDE_FILES, *cfg.exclude_files])
        self.own_dirs = [cfg.db_dir, *install_dirs()]

    def _own(self, path: str) -> bool:
        return any(under(path, d) for d in self.own_dirs)

    def skip_dir(self, name: str, path: str | None = None) -> bool:
        if is_hidden(name) or self.dirs.match(fold(name)):
            return True
        return path is not None and self._own(path)

    def skip_file(self, name: str) -> bool:
        name = fold(name)
        return bool(self.files.match(name)) or is_secret_document(name)

    def skip_path(self, path: str, root: str) -> bool:
        """判斷完整路徑是否被排除（單一路徑更新用，只看上層資料夾）。"""
        if self._own(path):
            return True
        rel = path[len(root):].lstrip("/")
        return any(self.skip_dir(p) for p in rel.split("/")[:-1])


def is_cloud_placeholder(st: os.stat_result) -> bool:
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & (_WIN_RECALL_ON_DATA_ACCESS | _WIN_RECALL_ON_OPEN | _WIN_OFFLINE):
        return True
    flags = getattr(st, "st_flags", 0)
    return bool(sys.platform == "darwin" and flags & _MAC_SF_DATALESS)


def _decode(data: bytes) -> str:
    """依序嘗試 UTF-8、CP950（Big5）、GB18030；容許結尾被截斷的多位元組字元。"""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    for enc in ("utf-8", "cp950", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError as e:
            if e.start >= len(data) - 4:
                try:
                    return data[: e.start].decode(enc)
                except UnicodeDecodeError:
                    pass
    return data.decode("utf-8", errors="replace")


def extract_summary(path: str, st: os.stat_result, cfg: Config) -> str:
    """讀文字檔開頭。使用者沒有開啟、或內容像密碼和金鑰時，回傳空字串。"""
    if not cfg.store_summary:
        return ""
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    if ext not in cfg.text_extensions and name not in cfg.text_filenames:
        return ""
    if st.st_size == 0 or st.st_size > cfg.max_summary_bytes or is_cloud_placeholder(st):
        return ""
    read_bytes = min(st.st_size, max(8192, int(cfg.summary_chars) * 6))
    try:
        # O_NOFOLLOW：檢查完到開檔之間，檔案被換成捷徑也不會跟過去
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as f:
            data = f.read(read_bytes)
    except OSError:
        return ""
    if b"\x00" in data:
        return ""  # 二進位檔
    text = _decode(data)
    if looks_sensitive(text):  # 檢查讀到的全部，不只是要存的那一小段
        return ""
    return " ".join(text.split())[: int(cfg.summary_chars)]


def file_record(path: str, st: os.stat_result, root: str, cfg: Config) -> tuple:
    name = os.path.basename(path)
    rel, project = rel_and_project(path, root)
    ext = os.path.splitext(name)[1].lower()
    return (
        path, root, rel, name, ext, project,
        st.st_size, st.st_mtime, extract_summary(path, st, cfg), time.time(),
    )


UPSERT_SQL = """
INSERT INTO files(path, root, rel_path, name, ext, project, size, mtime, summary, indexed_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(path) DO UPDATE SET
    root = excluded.root, rel_path = excluded.rel_path, name = excluded.name,
    ext = excluded.ext, project = excluded.project, size = excluded.size,
    mtime = excluded.mtime, summary = excluded.summary, indexed_at = excluded.indexed_at
"""


def upsert_records(conn: sqlite3.Connection, records: list[tuple]) -> None:
    if records:
        conn.executemany(UPSERT_SQL, records)


def iter_files(top: str, flt: PathFilter, on_error: Callable[[], None]) -> Iterator[tuple[str, os.stat_result]]:
    """逐一列出檔案。不跟著捷徑走，避免跑到使用者選的範圍外。"""
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            on_error()
            continue
        for e in entries:
            try:
                if e.is_symlink():
                    continue
                p = d.rstrip("/") + "/" + e.name if d != "/" else "/" + e.name
                if e.is_dir(follow_symlinks=False):
                    if not flt.skip_dir(e.name, p):
                        stack.append(p)
                elif e.is_file(follow_symlinks=False):
                    if not flt.skip_file(e.name):
                        yield p, e.stat(follow_symlinks=False)
            except OSError:
                on_error()


def scan_tree(conn: sqlite3.Connection, cfg: Config, root: str, top: str | None = None,
              progress: Callable[[int], None] | None = None, force: bool = False) -> ScanStats:
    """掃描 root 底下的 top（預設整個 root），新增／更新／刪除索引。force＝沒變動的檔案也重新讀。"""
    root = norm_path(root)
    top = norm_path(top) if top else root
    stats = ScanStats(roots=[top])
    t0 = time.time()
    flt = PathFilter(cfg)

    if top == root:
        rows = conn.execute("SELECT path, mtime, size FROM files WHERE root = ?", (root,))
    else:
        lo, hi = prefix_range(top)
        rows = conn.execute(
            "SELECT path, mtime, size FROM files WHERE path = ? OR (path >= ? AND path < ?)", (top, lo, hi)
        )
    existing = {r[0]: (r[1], r[2]) for r in rows}
    seen: set[str] = set()
    batch: list[tuple] = []

    def err() -> None:
        stats.errors += 1

    if os.path.isfile(top):
        candidates: Iterator = iter([(top, os.stat(top))]) if not flt.skip_file(os.path.basename(top)) else iter(())
    elif os.path.isdir(top):
        candidates = iter_files(top, flt, err)
    else:
        candidates = iter(())

    n = 0
    for path, st in candidates:
        seen.add(path)
        old = existing.get(path)
        if not force and old is not None and abs(old[0] - st.st_mtime) < 1e-6 and old[1] == st.st_size:
            stats.unchanged += 1
        else:
            try:
                batch.append(file_record(path, st, root, cfg))
            except OSError:
                stats.errors += 1
                continue
            if old is None:
                stats.added += 1
            else:
                stats.updated += 1
            if len(batch) >= BATCH_SIZE:
                upsert_records(conn, batch)
                conn.commit()
                batch.clear()
        n += 1
        if progress and n % 5000 == 0:
            progress(n)
    upsert_records(conn, batch)

    gone = [p for p in existing if p not in seen]
    for i in range(0, len(gone), BATCH_SIZE):
        chunk = gone[i : i + BATCH_SIZE]
        conn.executemany("DELETE FROM files WHERE path = ?", [(p,) for p in chunk])
    stats.removed = len(gone)
    conn.commit()
    stats.seconds = round(time.time() - t0, 2)
    return stats


def _content_mode(cfg: Config) -> str:
    return f"{cfg.store_summary}:{cfg.summary_chars}:{RULES_VERSION}"


def scan_all(conn: sqlite3.Connection, cfg: Config, progress: Callable[[str, int], None] | None = None) -> ScanStats:
    """掃描所有設定的根目錄，並移除已不在設定中的根目錄資料。"""
    total = ScanStats()
    t0 = time.time()
    mode = _content_mode(cfg)
    changed = mode != get_meta(conn, "content_mode")  # 設定改過，或上次沒掃完
    cleared = 0
    if not cfg.store_summary:  # 使用者關掉存內容：先清掉已存的文字，再做別的
        cleared = conn.execute("UPDATE files SET summary = '' WHERE summary <> ''").rowcount
        conn.commit()
    for root in cfg.roots:
        if not os.path.isdir(root):
            total.errors += 1
            continue
        s = scan_tree(conn, cfg, root, progress=(lambda n, r=root: progress(r, n)) if progress else None,
                      force=changed and cfg.store_summary)
        for k in ("added", "updated", "removed", "unchanged", "errors"):
            setattr(total, k, getattr(total, k) + getattr(s, k))
        total.roots.append(root)
    # 根目錄從設定檔移除後，清掉它的索引資料
    stale = [r[0] for r in conn.execute("SELECT DISTINCT root FROM files") if r[0] not in cfg.roots]
    for r in stale:
        cur = conn.execute("DELETE FROM files WHERE root = ?", (r,))
        total.removed += cur.rowcount
    total.seconds = round(time.time() - t0, 2)
    set_meta(conn, "last_scan", str(time.time()))
    set_meta(conn, "content_mode", mode)
    conn.commit()
    if cleared:
        try:
            vacuum(conn)
        except sqlite3.OperationalError:  # 有別的程式正在用；secure_delete 已經把內容覆寫掉了
            scrub(conn)
    elif total.removed or total.updated:
        scrub(conn)
    return total


# ---------- 單一路徑操作（監聽程式與 AI 的 CRUD 共用） ----------

def refresh_path(conn: sqlite3.Connection, cfg: Config, path: str, root: str | None = None) -> str:
    """依檔案目前狀態更新索引。回傳 'upserted'、'removed'、'rescanned' 或 'skipped'。"""
    path = norm_path(path)
    root = root or find_root(path, cfg.roots)
    if root is None:
        return "skipped"  # 不在使用者選的範圍內
    flt = PathFilter(cfg)
    if flt.skip_path(path, root):
        return "skipped"
    if is_linked(path):
        remove_path(conn, path)
        return "skipped"
    if os.path.isdir(path):
        if path != root and flt.skip_dir(os.path.basename(path), path):
            return "skipped"
        scan_tree(conn, cfg, root, path)
        return "rescanned"
    if os.path.isfile(path):
        if flt.skip_file(os.path.basename(path)):
            remove_path(conn, path)
            return "skipped"
        try:
            record = file_record(path, os.stat(path, follow_symlinks=False), root, cfg)
        except (FileNotFoundError, NotADirectoryError):  # 剛確認存在就被刪掉，例如暫存檔
            remove_path(conn, path)
            return "removed"
        # 這個位置以前可能是資料夾，底下的舊資料要清掉
        conn.execute("DELETE FROM files WHERE path >= ? AND path < ?", prefix_range(path))
        upsert_records(conn, [record])
        conn.commit()
        return "upserted"
    remove_path(conn, path)
    return "removed"


def remove_path(conn: sqlite3.Connection, path: str) -> int:
    """從索引移除檔案或整個資料夾（不會刪除實際檔案）。回傳移除筆數。"""
    path = norm_path(path)
    lo, hi = prefix_range(path)
    cur = conn.execute("DELETE FROM files WHERE path = ? OR (path >= ? AND path < ?)", (path, lo, hi))
    conn.commit()
    return cur.rowcount

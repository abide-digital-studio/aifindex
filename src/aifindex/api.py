"""索引的 CRUD 與查詢 API。CLI 與 MCP server 都呼叫這裡，回傳 JSON 友善的 dict。

CRUD 對象是「索引」，不是實際檔案：
- Create：add_path       把檔案或資料夾加入索引
- Read  ：search / recent / get_file / list_projects / stats / run_sql
- Update：update_info（標籤、備註）、add_path 也可重新索引
- Delete：remove         從索引移除（不刪實際檔案）
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from datetime import datetime

from .config import Config
from .db import connect, get_meta, scrub
from .paths import find_root, norm_path, prefix_range, real_path
from .scanner import refresh_path, remove_path

FIELDS = "id, path, root, rel_path, name, ext, project, size, mtime, summary, tags, note, indexed_at"
MAX_LIMIT = 500
SQL_TIMEOUT_SECONDS = 3.0
SQL_MAX_VALUE_BYTES = 10_000_000
_TERM_RE = re.compile(r'"([^"]+)"|(\S+)')


def _row(r: sqlite3.Row, with_summary: bool = True) -> dict:
    d = dict(r)
    d["modified"] = datetime.fromtimestamp(d["mtime"]).isoformat(timespec="seconds")
    d.pop("indexed_at", None)
    if not with_summary:
        d.pop("summary", None)
    if "score" in d and d["score"] is not None:
        d["score"] = round(d["score"], 3)
    return d


def _limit(n: int | None, default: int = 20) -> int:
    return max(1, min(int(n or default), MAX_LIMIT))


def _filters(ext=None, project=None, root=None, path_prefix=None, modified_within_days=None,
             tag=None) -> tuple[list[str], list]:
    where, args = [], []
    if ext:
        exts = [e.strip().lower() for e in (ext if isinstance(ext, list) else str(ext).split(",")) if e.strip()]
        exts = [e if e.startswith(".") else "." + e for e in exts]
        where.append(f"files.ext IN ({','.join('?' * len(exts))})")
        args += exts
    if project:
        where.append("files.project = ?")
        args.append(project)
    if root:
        where.append("files.root = ?")
        args.append(norm_path(root))
    if path_prefix:
        p = norm_path(path_prefix)
        lo, hi = prefix_range(p)
        where.append("(files.path = ? OR (files.path >= ? AND files.path < ?))")
        args += [p, lo, hi]
    if modified_within_days:
        where.append("files.mtime >= ?")
        args.append(time.time() - float(modified_within_days) * 86400)
    if tag:
        where.append("(',' || files.tags || ',') LIKE ?")
        args.append("%," + tag.strip() + ",%")
    return where, args


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(conn: sqlite3.Connection, query: str = "", limit: int = 20, offset: int = 0,
           with_summary: bool = True, **filters) -> dict:
    """搜尋檔名、路徑、標籤、備註，以及使用者選擇儲存的文字檔開頭。

    - 多個關鍵字以空白分隔，全部都要符合（AND）；"雙引號" 可包住含空白的片語。
    - ≥3 字的關鍵字走 FTS5 trigram（依 BM25 排序：檔名 > 標籤 > 路徑 > 備註 > 摘要）。
    - 1～2 字的關鍵字（例如「合約」）trigram 無法處理，自動改用 LIKE 比對。
    - 沒有關鍵字時，依修改時間由新到舊列出符合篩選條件的檔案。
    """
    terms = [a or b for a, b in _TERM_RE.findall(query or "")]
    long_terms = [t for t in terms if len(t) >= 3]
    short_terms = [t for t in terms if len(t) < 3]
    where, args = _filters(**filters)

    if long_terms:
        match = " AND ".join('"' + t.replace('"', '""') + '"' for t in long_terms)
        sql = (f"SELECT {', '.join('files.' + f.strip() for f in FIELDS.split(','))}, "
               "bm25(files_fts, 10.0, 4.0, 1.0, 6.0, 3.0) AS score "
               "FROM files_fts JOIN files ON files.id = files_fts.rowid WHERE files_fts MATCH ?")
        args = [match] + args
        order = "score"
    else:
        sql = f"SELECT {FIELDS}, NULL AS score FROM files WHERE 1=1"
        order = "files.mtime DESC"
    for t in short_terms:
        like = "%" + _like_escape(t) + "%"
        where.append("(" + " OR ".join(f"files.{c} LIKE ? ESCAPE '\\'" for c in
                                      ("name", "rel_path", "summary", "tags", "note")) + ")")
        args += [like] * 5
    if where:
        sql += " AND " + " AND ".join(where)
    lim = _limit(limit)
    sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
    rows = conn.execute(sql, args + [lim, max(0, int(offset or 0))]).fetchall()
    return {"query": query, "count": len(rows), "results": [_row(r, with_summary) for r in rows]}


def recent(conn: sqlite3.Connection, days: float = 7, limit: int = 50, **filters) -> dict:
    """最近修改的檔案（依修改時間由新到舊）。"""
    where, args = _filters(modified_within_days=days, **filters)
    sql = f"SELECT {FIELDS} FROM files WHERE " + " AND ".join(where) + " ORDER BY mtime DESC LIMIT ?"
    rows = conn.execute(sql, args + [_limit(limit, 50)]).fetchall()
    return {"days": days, "count": len(rows), "results": [_row(r, with_summary=False) for r in rows]}


def get_file(conn: sqlite3.Connection, path: str) -> dict | None:
    r = conn.execute(f"SELECT {FIELDS} FROM files WHERE path = ?", (norm_path(path),)).fetchone()
    return _row(r) if r else None


def list_projects(conn: sqlite3.Connection, root: str | None = None, limit: int = 200) -> dict:
    """各根目錄下第一層資料夾（專案）的檔案數、大小、最後修改時間。"""
    args: list = []
    sql = ("SELECT root, project, COUNT(*) AS files, SUM(size) AS bytes, MAX(mtime) AS last_mtime "
           "FROM files")
    if root:
        sql += " WHERE root = ?"
        args.append(norm_path(root))
    sql += " GROUP BY root, project ORDER BY last_mtime DESC LIMIT ?"
    rows = conn.execute(sql, args + [_limit(limit, 200)]).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["last_modified"] = datetime.fromtimestamp(d.pop("last_mtime") or 0).isoformat(timespec="seconds")
        d["project"] = d["project"] or "(根目錄檔案)"
        out.append(d)
    return {"count": len(out), "projects": out}


def stats(conn: sqlite3.Connection, cfg: Config | None = None) -> dict:
    total, size = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM files").fetchone()
    roots = [dict(r) for r in conn.execute(
        "SELECT root, COUNT(*) AS files FROM files GROUP BY root ORDER BY root")]
    exts = [dict(r) for r in conn.execute(
        "SELECT ext, COUNT(*) AS files FROM files GROUP BY ext ORDER BY files DESC LIMIT 15")]
    last_scan = get_meta(conn, "last_scan")
    out = {
        "files": total,
        "total_bytes": size,
        "roots": roots,
        "top_extensions": exts,
        "last_scan": datetime.fromtimestamp(float(last_scan)).isoformat(timespec="seconds") if last_scan else None,
    }
    if cfg:
        out["db_path"] = cfg.db_path
        out["db_bytes"] = os.path.getsize(cfg.db_path) if os.path.exists(cfg.db_path) else 0
        out["config"] = cfg.source
        out["configured_roots"] = cfg.roots
    return out


_READ_SQL = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


def run_sql(db_path: str, sql: str, limit: int = 200, timeout: float | None = None) -> dict:
    """唯讀 SQL 查詢（只允許 SELECT／WITH，用唯讀連線執行），超過 3 秒就中止。"""
    if not _READ_SQL.match(sql or "") or ";" in sql.strip().rstrip(";"):
        raise ValueError("只允許單一 SELECT 或 WITH 查詢")
    timeout = SQL_TIMEOUT_SECONDS if timeout is None else timeout
    conn = connect(db_path, readonly=True)
    deadline = time.monotonic() + timeout
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, SQL_MAX_VALUE_BYTES)  # 擋住一個函式就產生超大資料
    try:
        cur = conn.execute(sql)
        cols = [c[0] for c in cur.description or []]
        rows = cur.fetchmany(_limit(limit, 200))
        return {"columns": cols, "count": len(rows), "rows": [list(r) for r in rows]}
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise ValueError(f"查詢超過 {timeout:g} 秒，已中止。請加上篩選條件或縮小範圍") from e
        raise
    finally:
        conn.close()


# ---------- 寫入操作 ----------

def add_path(conn: sqlite3.Connection, cfg: Config, path: str) -> dict:
    """Create／Update：把檔案或資料夾加入索引，或依目前狀態重新索引。

    只能加使用者選的資料夾裡的檔案。先換成真實路徑再比對，用捷徑或 .. 也繞不過去。
    """
    p = real_path(path)
    if find_root(p, cfg.roots) is None:
        raise PermissionError(f"只能加入設定範圍內的檔案，這個路徑不在範圍內：{norm_path(path)}")
    if not os.path.exists(p):
        removed = remove_path(conn, p)
        scrub(conn)
        return {"path": p, "action": "not_found", "removed": removed}
    action = refresh_path(conn, cfg, p)
    scrub(conn)
    out: dict = {"path": p, "action": action}
    if action == "skipped":
        out["reason"] = "在排除清單裡，沒有加入"
    elif os.path.isfile(p):
        out["file"] = get_file(conn, p)
    else:
        lo, hi = prefix_range(p)
        out["files_indexed"] = conn.execute(
            "SELECT COUNT(*) FROM files WHERE path >= ? AND path < ?", (lo, hi)).fetchone()[0]
    return out


def _norm_tags(tags) -> str:
    items = tags if isinstance(tags, list) else re.split(r"[,，]", str(tags or ""))
    seen: list[str] = []
    for t in (x.strip() for x in items):
        if t and t not in seen:
            seen.append(t)
    return ",".join(seen)


def update_info(conn: sqlite3.Connection, path: str, tags=None, note: str | None = None,
                add_tags=None, remove_tags=None, append_note: str | None = None) -> dict:
    """Update：修改檔案的標籤與備註（重新掃描不會覆蓋）。"""
    current = get_file(conn, path)
    if not current:
        raise LookupError(f"索引中找不到：{norm_path(path)}")
    new_tags = _norm_tags(tags) if tags is not None else current["tags"]
    if add_tags:
        new_tags = _norm_tags(new_tags.split(",") + (add_tags if isinstance(add_tags, list) else _norm_tags(add_tags).split(",")))
    if remove_tags:
        drop = set(_norm_tags(remove_tags).split(","))
        new_tags = ",".join(t for t in new_tags.split(",") if t and t not in drop)
    new_note = note if note is not None else current["note"]
    if append_note:
        new_note = (new_note + "\n" + append_note).strip() if new_note else append_note
    conn.execute("UPDATE files SET tags = ?, note = ? WHERE path = ?", (new_tags, new_note, current["path"]))
    conn.commit()
    scrub(conn)
    return get_file(conn, current["path"])


def remove(conn: sqlite3.Connection, path: str) -> dict:
    """Delete：從索引移除檔案或整個資料夾。不會刪除硬碟上的檔案。"""
    p = norm_path(path)
    removed = remove_path(conn, p)
    scrub(conn)
    return {"path": p, "removed": removed,
            "note": "只移除索引資料，實際檔案未變動；若檔案仍在 roots 內，下次掃描會再被加回。"}

"""SQLite 連線與資料表結構。

設計重點
- WAL 模式：一個寫入者、多個讀取者可同時運作（監聽程式寫、AI 讀）。
- files_fts 使用 external content + trigram 分詞，支援中文片段搜尋（≥3 字）。
- 以 trigger 讓 files 與 files_fts 保持同步。
- 移除的資料真的清掉：secure_delete 把刪掉的內容覆寫成 0，FTS 也不留舊片段，
  scrub() 再清空暫存的 -wal 檔。
- 資料庫檔案的權限是 600，只有自己能讀寫。
"""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

from .config import make_private_dir
from .identity import command_hint

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT    NOT NULL UNIQUE,      -- 完整路徑（/ 分隔）
    root        TEXT    NOT NULL,             -- 所屬根目錄
    rel_path    TEXT    NOT NULL,             -- 相對根目錄的路徑
    name        TEXT    NOT NULL,             -- 檔名
    ext         TEXT    NOT NULL DEFAULT '',  -- 副檔名（小寫，含點）
    project     TEXT    NOT NULL DEFAULT '',  -- 根目錄下第一層資料夾
    size        INTEGER NOT NULL DEFAULT 0,   -- bytes
    mtime       REAL    NOT NULL DEFAULT 0,   -- 修改時間（Unix 秒）
    summary     TEXT    NOT NULL DEFAULT '',  -- 文字檔前段摘要
    tags        TEXT    NOT NULL DEFAULT '',  -- AI／使用者標籤（逗號分隔），重新掃描不會覆蓋
    note        TEXT    NOT NULL DEFAULT '',  -- AI／使用者備註，重新掃描不會覆蓋
    indexed_at  REAL    NOT NULL              -- 最後索引時間
);
CREATE INDEX IF NOT EXISTS idx_files_root    ON files(root);
CREATE INDEX IF NOT EXISTS idx_files_mtime   ON files(mtime);
CREATE INDEX IF NOT EXISTS idx_files_project ON files(project);
CREATE INDEX IF NOT EXISTS idx_files_ext     ON files(ext);

CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
    name, rel_path, summary, tags, note,
    content='files', content_rowid='id',
    tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON files BEGIN
    INSERT INTO files_fts(rowid, name, rel_path, summary, tags, note)
    VALUES (new.id, new.name, new.rel_path, new.summary, new.tags, new.note);
END;
CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, name, rel_path, summary, tags, note)
    VALUES ('delete', old.id, old.name, old.rel_path, old.summary, old.tags, old.note);
END;
CREATE TRIGGER IF NOT EXISTS files_au AFTER UPDATE OF name, rel_path, summary, tags, note ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, name, rel_path, summary, tags, note)
    VALUES ('delete', old.id, old.name, old.rel_path, old.summary, old.tags, old.note);
    INSERT INTO files_fts(rowid, name, rel_path, summary, tags, note)
    VALUES (new.id, new.name, new.rel_path, new.summary, new.tags, new.note);
END;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

BUSY_TIMEOUT_MS = 15_000
# FTS5 的 secure-delete 從 SQLite 3.42 開始有，早期版本有錯誤，3.44 以後才使用
FTS_SECURE_DELETE = sqlite3.sqlite_version_info >= (3, 44, 0)


def _protect_files(db_path: str) -> None:
    """資料庫和暫存檔的權限設成 600。SQLite 新建 -wal、-shm 時會沿用資料庫檔的權限。"""
    os.close(os.open(db_path, os.O_RDWR | os.O_CREAT, 0o600))
    for p in (db_path, db_path + "-wal", db_path + "-shm"):
        try:
            os.chmod(p, 0o600)
        except FileNotFoundError:
            pass


def connect(db_path: str, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        if not os.path.exists(db_path):
            raise FileNotFoundError(f"還沒有索引，請先執行：{command_hint('start')}")
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False)
        conn.execute("PRAGMA query_only = ON")
    else:
        make_private_dir(os.path.dirname(db_path) or ".")
        _protect_files(db_path)
        conn = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False)
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        init_schema(conn)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
        "ON CONFLICT(key) DO NOTHING",
        (str(SCHEMA_VERSION),),
    )
    if FTS_SECURE_DELETE:
        on = conn.execute("SELECT v FROM files_fts_config WHERE k = 'secure-delete'").fetchone()
        if not on or not on[0]:
            conn.execute("INSERT INTO files_fts(files_fts, rank) VALUES('secure-delete', 1)")
    conn.commit()


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def optimize(conn: sqlite3.Connection) -> None:
    """合併 FTS 索引段並更新統計，大量更新後執行。"""
    conn.execute("INSERT INTO files_fts(files_fts) VALUES('optimize')")
    conn.execute("PRAGMA optimize")
    set_meta(conn, "last_optimize", str(time.time()))
    conn.commit()


def scrub(conn: sqlite3.Connection) -> None:
    """移除或更新資料之後呼叫：讓舊內容不留在 FTS 片段和 -wal 檔裡。"""
    if not FTS_SECURE_DELETE:
        conn.execute("INSERT INTO files_fts(files_fts) VALUES('optimize')")
    conn.commit()
    conn.execute("PRAGMA busy_timeout = 2000")  # 有人在讀就不等太久，下次更新會再清
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


def vacuum(conn: sqlite3.Connection) -> None:
    """重新整理整個資料庫檔，把空出來的部分還給系統。"""
    conn.commit()
    conn.execute("VACUUM")
    scrub(conn)


def clear(conn: sqlite3.Connection) -> None:
    """清空整份索引，包含標籤和備註，並把舊內容從資料庫檔清掉。"""
    conn.commit()
    conn.executescript("DROP TABLE IF EXISTS files_fts; DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS meta;")
    init_schema(conn)
    vacuum(conn)

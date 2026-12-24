"""匯出 INDEX.md：給不能呼叫工具的 AI 閱讀的索引概要。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from . import api
from .config import Config, write_private
from .identity import command_hint


def _size(n: int | None) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def render_index(conn: sqlite3.Connection, cfg: Config, recent_days: int = 7, recent_limit: int = 40) -> str:
    st = api.stats(conn, cfg)
    lines = [
        "# 本機檔案索引概要",
        "",
        f"- 產生時間：{datetime.now().isoformat(timespec='seconds')}",
        f"- 檔案總數：{st['files']:,}（{_size(st['total_bytes'])}）",
        f"- 最後掃描：{st['last_scan'] or '尚未掃描'}",
        f"- 索引資料庫：`{cfg.db_path}`",
        "",
        f"> 完整查詢請用 MCP 工具 `search_files`，或執行：`{command_hint('search', '關鍵字', '--json')}`。",
        "",
        "## 根目錄",
        "",
        "| 根目錄 | 檔案數 |",
        "|---|---:|",
    ]
    lines += [f"| `{r['root']}` | {r['files']:,} |" for r in st["roots"]]
    lines += ["", "## 專案（依最後修改排序）", "", "| 根目錄 | 專案 | 檔案數 | 大小 | 最後修改 |", "|---|---|---:|---:|---|"]
    for p in api.list_projects(conn, limit=200)["projects"]:
        lines.append(f"| `{p['root']}` | {p['project']} | {p['files']:,} | {_size(p['bytes'])} | {p['last_modified']} |")
    lines += ["", f"## 最近 {recent_days} 天修改的檔案（最多 {recent_limit} 筆）", ""]
    rec = api.recent(conn, days=recent_days, limit=recent_limit)["results"]
    if rec:
        lines += [f"- {r['modified']}  `{r['path']}`" for r in rec]
    else:
        lines.append("（無）")
    lines += ["", "## 副檔名分布（前 15）", "", "| 副檔名 | 檔案數 |", "|---|---:|"]
    lines += [f"| {e['ext'] or '(無)'} | {e['files']:,} |" for e in st["top_extensions"]]
    return "\n".join(lines) + "\n"


def export_index(conn: sqlite3.Connection, cfg: Config, path: str | None = None) -> str:
    out = path or cfg.export_path
    write_private(out, render_index(conn, cfg))
    return out

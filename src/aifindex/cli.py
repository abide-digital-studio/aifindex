"""命令列介面。search、recent、projects 加上 --json，方便 AI 解析；其他查詢指令固定輸出 JSON。"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from . import __version__, api, setup_wizard
from .config import data_dir, default_config_path, load_config
from .db import clear, connect, optimize
from .exporter import export_index
from .identity import APP_NAME, command_hint, executable, shell_join
from .scanner import scan_all


def _out(data, as_json: bool, text_fn=None) -> None:
    if as_json or text_fn is None:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        text_fn(data)


def _print_files(data: dict) -> None:
    rows = data.get("results", [])
    if not rows:
        print("（沒有符合的檔案）")
        return
    for r in rows:
        extra = f"  [{r['tags']}]" if r.get("tags") else ""
        print(f"{r['modified']}  {r['size']:>10,}  {r['path']}{extra}")
    print(f"\n共 {data['count']} 筆")


def _progress(root: str, n: int) -> None:
    print(f"  {root}：已掃描 {n:,} 個檔案…", flush=True)


def _config_path(cfg_path) -> Path:
    return Path(cfg_path).expanduser() if cfg_path else default_config_path()


def _setup(a, cfg_path) -> None:
    p = setup_wizard.run(_config_path(cfg_path), a.root, a.store_text, a.allow_broad)
    extra = ["--config", str(cfg_path)] if cfg_path else []
    print(f"\n已建立設定檔：{p}")
    print("要改資料夾，或加上更多資料夾，編輯裡面的 roots，再重新執行。")
    print("接上你的 AI：另開一個終端機視窗，執行下面這行，再照印出的說明設定。")
    print(f"  {command_hint(*extra, 'mcp-config')}\n")


def _existing_config_error(p: Path) -> ValueError:
    return ValueError(f"設定檔已經存在。要改資料夾，請編輯裡面的 roots：{p}")


def cmd_init(a, cfg_path):
    p = _config_path(cfg_path)
    if p.exists():
        raise _existing_config_error(p)
    _setup(a, cfg_path)


def cmd_config(a, cfg_path):
    cfg = load_config(cfg_path)
    if a.check:  # 給腳本用：有沒有選好資料夾
        raise SystemExit(0 if cfg.roots else 1)
    if a.print:
        print({"data-dir": data_dir(), "config": _config_path(cfg_path), "db": cfg.db_path,
               "lock": cfg.lock_path}[a.print])
        return
    print(f"設定檔：{cfg.source}")
    print(f"資料庫：{cfg.db_path}")
    print(f"INDEX.md：{cfg.export_path}")
    print(f"存文字檔開頭：{'是，最多 %d 字' % cfg.summary_chars if cfg.store_summary else '否'}")
    print("索引的資料夾：")
    for r in cfg.roots:
        print(f"  - {r}{'' if os.path.isdir(r) else '（不存在）'}")
    if not cfg.roots:
        print("  （還沒有選）")
    _warn_rejected(cfg)


def _warn_rejected(cfg) -> None:
    for r in cfg.rejected_roots:
        print(f"沒有索引：{r}（在隱藏或系統資料夾裡，常放登入資料）")


def _require_roots(cfg) -> None:
    _warn_rejected(cfg)
    if not cfg.roots:
        if cfg.source.startswith("("):
            raise ValueError(f"還沒有選資料夾，請先執行：{command_hint('start')}")
        raise ValueError(f"設定檔沒有可以索引的資料夾，請編輯裡面的 roots：{cfg.source}")


def do_scan(cfg) -> None:
    _require_roots(cfg)
    print(f"開始掃描（{len(cfg.roots)} 個資料夾）…", flush=True)
    conn = connect(cfg.db_path)
    try:
        s = scan_all(conn, cfg, progress=_progress)
        if s.added + s.updated + s.removed > 1000:
            optimize(conn)
        out = export_index(conn, cfg)
    finally:
        conn.close()
    print(f"完成：新增 {s.added:,}、更新 {s.updated:,}、移除 {s.removed:,}、未變動 {s.unchanged:,}、"
          f"略過（無權限等）{s.errors:,}，耗時 {s.seconds} 秒")
    print(f"索引：{cfg.db_path}")
    print(f"概要：{out}")


def cmd_scan(a, cfg_path):
    do_scan(load_config(cfg_path))


def cmd_watch(a, cfg_path):
    from .watcher import SingleInstanceLock, Watcher

    cfg = load_config(cfg_path)
    _require_roots(cfg)
    lock = SingleInstanceLock(cfg.lock_path)
    if not lock.acquire():
        print("監聽程式已經在執行（例如開機自動啟動），索引會自動更新，不需要再開一個。")
        print(f"只想手動補掃一次：{command_hint('scan')}")
        return
    try:
        if not a.no_scan:
            do_scan(cfg)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
        print("監聽中，檔案變動會自動更新索引（Ctrl+C 結束）…", flush=True)
        Watcher(cfg).run_forever()
    finally:
        lock.release()


def cmd_start(a, cfg_path):
    p = _config_path(cfg_path)
    if not p.exists():
        _setup(a, cfg_path)
    elif a.root:
        raise _existing_config_error(p)
    a.no_scan = False
    if a.once:
        do_scan(load_config(cfg_path))
    else:
        cmd_watch(a, cfg_path)


def cmd_rebuild(a, cfg_path):
    from .watcher import SingleInstanceLock

    cfg = load_config(cfg_path)
    if not a.no_scan:
        _require_roots(cfg)
    if not a.yes:
        print("會清空整份索引，包含標籤和備註。不會動到你的檔案。")
        if not sys.stdin.isatty() or input("確定嗎？[y/N] ").strip().lower() not in setup_wizard.YES:
            print("沒有清空。不想被詢問，可以加上 --yes。")
            raise SystemExit(1)
    lock = SingleInstanceLock(cfg.lock_path)
    if not lock.acquire():
        raise ValueError("監聽程式正在執行，請先停掉它（關掉視窗，或移除開機自動啟動），再重新執行")
    try:
        conn = connect(cfg.db_path)
        try:
            clear(conn)
            out = export_index(conn, cfg)
        finally:
            conn.close()
        print(f"已清空索引，概要也更新了：{out}")
        if not a.no_scan:
            do_scan(cfg)
    finally:
        lock.release()


def _ro(cfg_path):
    cfg = load_config(cfg_path)
    return cfg, connect(cfg.db_path, readonly=True)


def _filters(a) -> dict:
    return dict(ext=a.ext, project=a.project, path_prefix=a.path, modified_within_days=a.days, tag=a.tag)


def cmd_search(a, cfg_path):
    _, conn = _ro(cfg_path)
    data = api.search(conn, " ".join(a.query), limit=a.limit, offset=a.offset, **_filters(a))
    _out(data, a.json, _print_files)


def cmd_recent(a, cfg_path):
    _, conn = _ro(cfg_path)
    data = api.recent(conn, days=a.days or 7, limit=a.limit, ext=a.ext, project=a.project, path_prefix=a.path)
    _out(data, a.json, _print_files)


def cmd_get(a, cfg_path):
    _, conn = _ro(cfg_path)
    data = api.get_file(conn, a.path) or {"path": a.path, "found": False}
    _out(data, True)


def cmd_projects(a, cfg_path):
    _, conn = _ro(cfg_path)
    data = api.list_projects(conn, root=a.root, limit=a.limit)

    def text(d):
        for p in d["projects"]:
            print(f"{p['last_modified']}  {p['files']:>8,} 檔  {p['root']} / {p['project']}")
    _out(data, a.json, text)


def cmd_stats(a, cfg_path):
    cfg, conn = _ro(cfg_path)
    _out(api.stats(conn, cfg), True)


def cmd_sql(a, cfg_path):
    cfg = load_config(cfg_path)
    _out(api.run_sql(cfg.db_path, a.sql, limit=a.limit), True)


def _rw(cfg_path):
    cfg = load_config(cfg_path)
    return cfg, connect(cfg.db_path)


def cmd_add(a, cfg_path):
    cfg, conn = _rw(cfg_path)
    _out(api.add_path(conn, cfg, a.path), True)


def cmd_tag(a, cfg_path):
    _, conn = _rw(cfg_path)
    split = lambda s: [t for t in s.split(",") if t.strip()] if s is not None else None  # noqa: E731
    data = api.update_info(conn, a.path, tags=split(a.set), add_tags=split(a.add), remove_tags=split(a.remove),
                           note=a.note, append_note=a.append_note)
    _out(data, True)


def cmd_remove(a, cfg_path):
    _, conn = _rw(cfg_path)
    _out(api.remove(conn, a.path), True)


def cmd_export(a, cfg_path):
    cfg, conn = _ro(cfg_path)
    print(export_index(conn, cfg, a.output))


def cmd_optimize(a, cfg_path):
    _, conn = _rw(cfg_path)
    optimize(conn)
    print("FTS 索引已整理完成")


def cmd_mcp(a, cfg_path):
    from .mcp_server import main as mcp_main

    mcp_main(cfg_path, allow_write=a.allow_write)


def _claude_desktop_path() -> str:
    if sys.platform == "win32":
        return "%APPDATA%\\Claude\\claude_desktop_config.json"
    if sys.platform == "darwin":
        return "~/Library/Application Support/Claude/claude_desktop_config.json"
    return "（Claude Desktop 目前沒有 Linux 版，請改用 Claude Code）"


def mcp_snippets(exe: str, args: list[str]) -> dict[str, str]:
    q = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731  JSON 字串也是合法的 TOML 字串
    run = shell_join([exe, *args])
    servers = json.dumps({"mcpServers": {APP_NAME: {"command": exe, "args": args}}}, ensure_ascii=False, indent=2)
    return {
        "claude-code": f"# Claude Code：執行這行\nclaude mcp add {APP_NAME} --scope user -- {run}",
        "claude-desktop": f"# Claude Desktop：把下面內容合併到 {_claude_desktop_path()}，然後重開 Claude\n" + servers,
        "codex": f"# Codex：執行這行\ncodex mcp add {APP_NAME} -- {run}\n\n"
                 "# 或手動加到 ~/.codex/config.toml：\n"
                 f"[mcp_servers.{APP_NAME}]\ncommand = {q(exe)}\nargs = [{', '.join(q(x) for x in args)}]",
        "gemini": "# Gemini CLI：把下面內容合併到 ~/.gemini/settings.json\n" + servers,
        "json": "# 其他支援 MCP 的工具，通用格式\n" + servers,
    }


def cmd_mcp_config(a, cfg_path):
    args = ["--config", os.path.abspath(cfg_path)] if cfg_path else []
    args += ["mcp"] + (["--allow-write"] if a.allow_write else [])
    snippets = mcp_snippets(executable(), args)
    keys = list(snippets) if a.client == "all" else [a.client]
    print("\n\n".join(snippets[k] for k in keys))


def cmd_tools(a, cfg_path):
    from .tools import tool_schemas

    print(json.dumps(tool_schemas(a.format, include_write=a.allow_write), ensure_ascii=False, indent=2))


def _parse_call_args(name: str, raw_args: list[str]) -> dict:
    """接受 JSON（'{"query": "合約"}'、- 代表 stdin）或 key=value（query=合約 limit=5），後者各種 shell 都好打。"""
    from .tools import TOOLS

    if not raw_args:
        return {}
    if len(raw_args) == 1 and (raw_args[0] == "-" or raw_args[0].lstrip().startswith("{")):
        raw = sys.stdin.read() if raw_args[0] == "-" else raw_args[0]
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError as e:
            raise ValueError(f"參數必須是 JSON 物件：{e}") from e
        if not isinstance(data, dict):
            raise ValueError("參數必須是 JSON 物件，例如 {\"query\": \"合約\"}")
        return data
    props = next(t for t in TOOLS if t["name"] == name)["parameters"].get("properties", {})
    out: dict = {}
    for item in raw_args:
        if "=" not in item:
            raise ValueError(f"參數格式應為 key=value：{item}")
        k, v = item.split("=", 1)
        typ = props.get(k, {}).get("type")
        if k not in props:
            raise ValueError(f"{name} 沒有參數 {k}（可用：{', '.join(props)}）")
        if typ == "integer":
            out[k] = int(v)
        elif typ == "number":
            out[k] = float(v)
        elif typ == "boolean":
            out[k] = v.lower() in ("1", "true", "yes", "y")
        elif typ == "array":
            out[k] = [x.strip() for x in v.split(",") if x.strip()]
        else:
            out[k] = v
    return out


def cmd_call(a, cfg_path):
    from .tools import call_tool

    args = _parse_call_args(a.name, a.args)
    result = call_tool(a.name, args, load_config(cfg_path), allow_write=a.allow_write)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if isinstance(result, dict) and "error" in result:
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=APP_NAME, description="讓 AI 找得到你電腦裡的檔案：本機檔案索引")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    p.add_argument("--config", help="設定檔路徑（預設位置用 config 指令查）")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    def setup_options(sp):
        sp.add_argument("--root", action="append", metavar="資料夾", help="要索引的資料夾，可重複指定；不給就會詢問")
        sp.add_argument("--store-text", action="store_true",
                        help="和 --root 一起用：存文字檔開頭約 400 字，接上的 AI 看得到")
        sp.add_argument("--allow-broad", action="store_true", help="和 --root 一起用：允許整個家目錄或整顆磁碟")

    sp = add("init", cmd_init, "選資料夾、產生設定檔，不掃描")
    setup_options(sp)
    sp = add("config", cmd_config, "顯示設定檔、資料庫位置和索引的資料夾")
    sp.add_argument("--check", action="store_true", help="給腳本用：選好資料夾了就以代碼 0 結束")
    sp.add_argument("--print", choices=["data-dir", "config", "db", "lock"], help="給腳本用：只印出一個路徑")
    sp = add("start", cmd_start, "啟動：第一次先選資料夾 → 掃描 → 持續監聽")
    setup_options(sp)
    sp.add_argument("--once", action="store_true", help="只掃描一次，不持續監聽")
    add("scan", cmd_scan, "掃描（第一次為全量，之後只更新變動）")
    sp = add("watch", cmd_watch, "持續監聽檔案變動")
    sp.add_argument("--no-scan", action="store_true", help="啟動時不先掃描")

    def filters(sp, days_default=None):
        sp.add_argument("--ext", help="副檔名，可逗號分隔，例：py,md")
        sp.add_argument("--project", help="專案（根目錄下第一層資料夾）")
        sp.add_argument("--path", help="限定某資料夾底下")
        sp.add_argument("--days", type=float, default=days_default, help="最近 N 天修改")
        sp.add_argument("--limit", type=int, default=20)
        sp.add_argument("--json", action="store_true", help="輸出 JSON")

    sp = add("search", cmd_search, "搜尋")
    sp.add_argument("query", nargs="*", default=[])
    filters(sp)
    sp.add_argument("--tag", help="限定標籤")
    sp.add_argument("--offset", type=int, default=0)
    sp = add("recent", cmd_recent, "最近修改的檔案")
    filters(sp, days_default=7)
    sp = add("get", cmd_get, "取得單一檔案的索引資料")
    sp.add_argument("path")
    sp = add("projects", cmd_projects, "列出專案")
    sp.add_argument("--root")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--json", action="store_true")
    add("stats", cmd_stats, "索引統計")
    sp = add("sql", cmd_sql, "唯讀 SQL 查詢（SELECT／WITH）")
    sp.add_argument("sql")
    sp.add_argument("--limit", type=int, default=200)

    sp = add("add", cmd_add, "Create／Update：把檔案或資料夾加入索引或重新索引")
    sp.add_argument("path")
    sp = add("tag", cmd_tag, "Update：修改標籤與備註")
    sp.add_argument("path")
    sp.add_argument("--set", help="整組取代標籤，逗號分隔")
    sp.add_argument("--add", help="新增標籤，逗號分隔")
    sp.add_argument("--remove", help="移除標籤，逗號分隔")
    sp.add_argument("--note", help="取代備註")
    sp.add_argument("--append-note", help="追加一行備註")
    sp = add("remove", cmd_remove, "Delete：從索引移除（不刪實際檔案）")
    sp.add_argument("path")

    sp = add("export", cmd_export, "匯出 INDEX.md 概要")
    sp.add_argument("--output", help="輸出路徑")
    add("optimize", cmd_optimize, "整理 FTS 索引（大量更新後執行）")
    sp = add("rebuild", cmd_rebuild, "清空整份索引（包含標籤和備註），再重新掃描")
    sp.add_argument("--no-scan", action="store_true", help="只清空，不重新掃描")
    sp.add_argument("--yes", action="store_true", help="不詢問，直接執行")
    sp = add("mcp", cmd_mcp, "啟動 MCP server（stdio），給 AI agent 使用")
    sp.add_argument("--allow-write", action="store_true", help="開放寫入工具（預設只能讀取）")
    sp = add("mcp-config", cmd_mcp_config, "印出 Claude、Codex、Gemini 的 MCP 設定")
    sp.add_argument("--client", default="all",
                    choices=["all", "claude-code", "claude-desktop", "codex", "gemini", "json"])
    sp.add_argument("--allow-write", action="store_true", help="設定成開放寫入工具（預設只能讀取）")

    from .tools import PROVIDERS, TOOL_NAMES

    sp = add("tools", cmd_tools, "輸出工具定義（OpenAI／Anthropic／Gemini function calling 格式）")
    sp.add_argument("--format", default="openai", choices=PROVIDERS)
    sp.add_argument("--allow-write", action="store_true", help="也輸出寫入工具（預設只有讀取）")
    sp = add("call", cmd_call, "執行任一工具，參數為 JSON（任何能執行指令的 AI 都能用）")
    sp.add_argument("name", choices=TOOL_NAMES)
    sp.add_argument("args", nargs="*",
                    help='參數：key=value（例：query=合約 limit=5），或一個 JSON 物件，或 - 從 stdin 讀 JSON')
    sp.add_argument("--allow-write", action="store_true", help="允許寫入工具（預設只能讀取）")
    return p


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    os.umask(0o077)  # 這個程式新建的檔案，只有自己能讀寫
    a = build_parser().parse_args(argv)
    try:
        a.fn(a, a.config)
    except setup_wizard.SetupCancelled:
        print("沒有選資料夾，已結束，沒有掃描任何檔案。")
        return 0
    except FileNotFoundError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    except (ValueError, LookupError, PermissionError) as e:
        if getattr(a, "json", False) or a.cmd in ("tag", "sql", "get", "add", "remove"):
            print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"錯誤：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

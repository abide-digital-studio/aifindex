"""MCP server：讓 Claude Code、Claude Desktop、OpenAI Codex、Gemini CLI 等
支援 MCP 的 AI 查詢索引。預設只有讀取工具，加上 --allow-write 才有寫入工具。

啟動：aifindex mcp（stdio）。工具的名稱、參數與執行邏輯都來自 tools.py，與 function calling 一致。
"""

from __future__ import annotations

from typing import Any

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .config import load_config
from .identity import APP_NAME
from .tools import TOOLS, call_tool, system_prompt


def instructions(allow_write: bool) -> str:
    tools = [t for t in TOOLS if allow_write or not t["write"]]
    return system_prompt(allow_write) + "\n\n工具一覽：\n" + "\n".join(
        f"- {t['name']}{'（寫入）' if t['write'] else ''}：{t['description']}" for t in tools)


_DESC = {t["name"]: t["description"] for t in TOOLS}


def build_server(config_path: str | None = None, allow_write: bool = False) -> Any:
    cfg = load_config(config_path)
    server = _Server(name=APP_NAME, instructions=instructions(allow_write))

    def run(name: str, args: dict) -> dict:
        return call_tool(name, args, cfg, allow_write=allow_write)

    @server.tool(description=_DESC["search_files"])
    def search_files(query: str = "", ext: str = "", project: str = "", path_prefix: str = "",
                     modified_within_days: float = 0, tag: str = "", limit: int = 20, offset: int = 0,
                     with_summary: bool = True) -> dict:
        return run("search_files", dict(query=query, ext=ext, project=project, path_prefix=path_prefix,
                                        modified_within_days=modified_within_days or None, tag=tag,
                                        limit=limit, offset=offset, with_summary=with_summary))

    @server.tool(description=_DESC["recent_changes"])
    def recent_changes(days: float = 7, ext: str = "", project: str = "", path_prefix: str = "",
                       limit: int = 50) -> dict:
        return run("recent_changes", dict(days=days, ext=ext, project=project, path_prefix=path_prefix,
                                          limit=limit))

    @server.tool(description=_DESC["get_file"])
    def get_file(path: str) -> dict:
        return run("get_file", {"path": path})

    @server.tool(description=_DESC["list_projects"])
    def list_projects(root: str = "", limit: int = 200) -> dict:
        return run("list_projects", {"root": root, "limit": limit})

    @server.tool(description=_DESC["index_stats"])
    def index_stats() -> dict:
        return run("index_stats", {})

    @server.tool(description=_DESC["run_sql"])
    def run_sql(sql: str, limit: int = 200) -> dict:
        return run("run_sql", {"sql": sql, "limit": limit})

    if allow_write:
        @server.tool(description=_DESC["add_to_index"])
        def add_to_index(path: str) -> dict:
            return run("add_to_index", {"path": path})

        @server.tool(description=_DESC["update_file_info"])
        def update_file_info(path: str, tags: list[str] | None = None, add_tags: list[str] | None = None,
                             remove_tags: list[str] | None = None, note: str | None = None,
                             append_note: str = "") -> dict:
            return run("update_file_info", dict(path=path, tags=tags, add_tags=add_tags,
                                                remove_tags=remove_tags, note=note, append_note=append_note))

        @server.tool(description=_DESC["remove_from_index"])
        def remove_from_index(path: str) -> dict:
            return run("remove_from_index", {"path": path})

    return server


def main(config_path: str | None = None, allow_write: bool = False) -> None:
    build_server(config_path, allow_write=allow_write).run()

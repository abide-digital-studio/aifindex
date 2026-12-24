import asyncio
import json
import os
import shutil
import sys
import time

from aifindex import api
from aifindex.cli import main as cli_main
from aifindex.db import connect
from aifindex.scanner import scan_all
from aifindex.watcher import Watcher

from conftest import write


def wait_for(fn, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.2)
    return False


def test_watcher_create_modify_delete_move(env):
    cfg, root = env["cfg"], env["root"]
    scan_all(env["conn"], cfg)
    w = Watcher(cfg)
    w.start()
    try:
        def q(term):
            c = connect(cfg.db_path, readonly=True)
            try:
                return api.search(c, term)["count"]
            finally:
                c.close()

        write(root + "/projA/watch.md", "即時監聽測試內容")
        assert wait_for(lambda: q("即時監聽測試") == 1)

        write(root + "/projA/watch.md", "內容已經改成排程系統")
        assert wait_for(lambda: q("排程系統") == 1 and q("即時監聽測試") == 0)

        shutil.move(root + "/projA", root + "/projZ")
        assert wait_for(lambda: q("projZ/watch") == 1 and q("projA/watch") == 0)

        os.remove(root + "/projZ/watch.md")
        assert wait_for(lambda: q("排程系統") == 0)

        write(root + "/projB/node_modules/y.js", "排除資料夾不應被索引")
        time.sleep(2)
        assert q("排除資料夾不應") == 0
    finally:
        w.stop()


def test_cli_json(env, capsys):
    assert cli_main(["--config", env["cfg_path"], "scan"]) == 0
    capsys.readouterr()
    assert cli_main(["--config", env["cfg_path"], "search", "合約", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["count"] == 1
    p = env["root"] + "/projA/README.md"
    assert cli_main(["--config", env["cfg_path"], "tag", p, "--add", "文件", "--note", "說明"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["tags"] == "文件" and data["note"] == "說明"
    assert cli_main(["--config", env["cfg_path"], "sql", "DROP TABLE files"]) == 1


def test_mcp_stdio_roundtrip(env):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    scan_all(env["conn"], env["cfg"])
    p = env["root"] + "/projA/README.md"

    def text(res):
        return json.loads(res.content[0].text)

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "aifindex", "--config", env["cfg_path"], "mcp", "--allow-write"],
                                       env={**os.environ})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                assert {"search_files", "add_to_index", "update_file_info", "remove_from_index"} <= names
                assert text(await s.call_tool("search_files", {"query": "合約"}))["count"] == 1
                f = text(await s.call_tool("update_file_info", {"path": p, "add_tags": ["mcp"]}))
                assert f["tags"] == "mcp"
                assert text(await s.call_tool("remove_from_index", {"path": p}))["removed"] == 1
                assert text(await s.call_tool("add_to_index", {"path": p}))["action"] == "upserted"
                assert "error" in text(await s.call_tool("run_sql", {"sql": "DELETE FROM files"}))

    asyncio.run(run())


def test_single_instance_lock(env):
    from aifindex.watcher import SingleInstanceLock

    a = SingleInstanceLock(env["cfg"].lock_path)
    b = SingleInstanceLock(env["cfg"].lock_path)
    assert a.acquire()
    assert not b.acquire()
    a.release()
    assert b.acquire()
    b.release()


def test_cli_watch_refuses_second_instance(env, capsys):
    from aifindex.watcher import SingleInstanceLock

    held = SingleInstanceLock(env["cfg"].lock_path)
    assert held.acquire()
    try:
        assert cli_main(["--config", env["cfg_path"], "watch"]) == 0
        assert "已經在執行" in capsys.readouterr().out
    finally:
        held.release()


def test_inotify_limit_falls_back_to_reconcile(env, monkeypatch, caplog):
    import errno
    import logging

    from watchdog.observers import Observer

    def boom(self):
        raise OSError(errno.ENOSPC, "inotify watch limit reached")

    monkeypatch.setattr(Observer, "start", boom)
    monkeypatch.setattr(sys, "platform", "linux")
    w = Watcher(env["cfg"])
    with caplog.at_level(logging.WARNING, logger="aifindex.watch"):
        w.start()
    try:
        assert w.live is False
        assert "max_user_watches" in caplog.text
        # 即時監聽失敗時，手動事件仍能透過寫入執行緒套用
        write(env["root"] + "/projA/fallback.md", "降級模式測試內容")
        assert w.apply([("changed", env["root"] + "/projA/fallback.md", False)]) == 1
    finally:
        w.stop()

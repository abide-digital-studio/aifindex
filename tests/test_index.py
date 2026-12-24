import os
import time

import pytest

from aifindex import api
from aifindex.db import connect
from aifindex.exporter import export_index
from aifindex.scanner import scan_all

from conftest import write


def paths(result):
    return sorted(r["rel_path"] for r in result["results"])


def test_scan_respects_excludes(env):
    s = scan_all(env["conn"], env["cfg"])
    assert s.added == 4
    rows = [r[0] for r in env["conn"].execute("SELECT rel_path FROM files ORDER BY rel_path")]
    assert rows == ["projA/README.md", "projA/src/main.py", "projB/blob.bin", "projB/docs/notes.txt"]
    assert not any(".env" in r or "node_modules" in r for r in rows)


def test_summary_binary_and_big5(env):
    scan_all(env["conn"], env["cfg"])
    blob = api.get_file(env["conn"], os.path.join(env["root"], "projB/blob.bin"))
    assert blob["summary"] == ""
    notes = api.get_file(env["conn"], os.path.join(env["root"], "projB/docs/notes.txt"))
    assert "預算規劃" in notes["summary"]


def test_incremental_scan(env):
    conn, cfg, root = env["conn"], env["cfg"], env["root"]
    scan_all(conn, cfg)
    s = scan_all(conn, cfg)
    assert (s.added, s.updated, s.removed, s.unchanged) == (0, 0, 0, 4)

    time.sleep(0.01)
    write(root + "/projA/README.md", "# 改版\n新的內容：倉儲排程")
    os.remove(root + "/projA/src/main.py")
    write(root + "/projC/new.md", "新增檔案")
    s = scan_all(conn, cfg)
    assert (s.added, s.updated, s.removed) == (1, 1, 1)
    assert api.search(conn, "倉儲排程")["count"] == 1
    assert api.search(conn, "合約管理")["count"] == 0  # 舊內容已從全文索引移除


def test_search_long_short_and_filters(env):
    conn = env["conn"]
    scan_all(conn, env["cfg"])
    assert paths(api.search(conn, "合約管理")) == ["projA/README.md"]   # trigram
    assert paths(api.search(conn, "合約")) == ["projA/README.md"]       # 2 字走 LIKE
    assert paths(api.search(conn, "合約 採購流程")) == ["projA/README.md"]  # 混合 AND
    assert api.search(conn, "合約 預算規劃")["count"] == 0
    assert paths(api.search(conn, "", ext="py")) == ["projA/src/main.py"]
    assert paths(api.search(conn, "", project="projB")) == ["projB/blob.bin", "projB/docs/notes.txt"]
    assert paths(api.search(conn, "README")) == ["projA/README.md"]   # 檔名，大小寫不敏感
    assert paths(api.search(conn, "readme")) == ["projA/README.md"]
    assert api.search(conn, '"50%_x"')["count"] == 0                   # 特殊字元不出錯


def test_crud_tags_notes_survive_rescan(env):
    conn, cfg, root = env["conn"], env["cfg"], env["root"]
    scan_all(conn, cfg)
    p = root + "/projA/README.md"
    f = api.update_info(conn, p, add_tags=["合約", "重要"], note="客戶 A 的合約系統")
    assert f["tags"] == "合約,重要"
    api.update_info(conn, p, remove_tags=["重要"], append_note="2026 年版")
    assert api.search(conn, "客戶 A")["count"] == 1
    assert paths(api.search(conn, "", tag="合約")) == ["projA/README.md"]

    time.sleep(0.01)
    write(p, "# 改版內容")
    scan_all(conn, cfg)
    f = api.get_file(conn, p)
    assert f["tags"] == "合約" and f["note"] == "客戶 A 的合約系統\n2026 年版"

    with pytest.raises(LookupError):
        api.update_info(conn, root + "/nope.md", tags=["x"])


def test_add_and_remove(env, tmp_path):
    conn, cfg, root = env["conn"], env["cfg"], env["root"]
    scan_all(conn, cfg)
    r = api.remove(conn, root + "/projA")
    assert r["removed"] == 2
    assert api.search(conn, "", project="projA")["count"] == 0
    assert os.path.exists(root + "/projA/README.md")  # 實際檔案還在

    r = api.add_path(conn, cfg, root + "/projA")
    assert r["action"] == "rescanned" and r["files_indexed"] == 2

    outside = tmp_path / "outside.md"
    outside.write_text("外部檔案內容", encoding="utf-8")
    with pytest.raises(PermissionError):
        api.add_path(conn, cfg, str(outside))

    r = api.add_path(conn, cfg, root + "/does-not-exist.md")
    assert r["action"] == "not_found"


def test_removed_root_is_purged(env):
    conn, cfg = env["conn"], env["cfg"]
    scan_all(conn, cfg)
    cfg.roots = []
    s = scan_all(conn, cfg)
    assert s.removed == 4


def test_run_sql_is_read_only(env):
    conn, cfg = env["conn"], env["cfg"]
    scan_all(conn, cfg)
    r = api.run_sql(cfg.db_path, "SELECT project, COUNT(*) AS n FROM files GROUP BY project ORDER BY project")
    assert r["rows"] == [["projA", 2], ["projB", 2]]
    for bad in ("DELETE FROM files", "SELECT 1; DELETE FROM files", "UPDATE files SET note='x'"):
        with pytest.raises(ValueError):
            api.run_sql(cfg.db_path, bad)
    ro = connect(cfg.db_path, readonly=True)
    with pytest.raises(Exception):
        ro.execute("DELETE FROM files")
    ro.close()


def test_recent_projects_stats_export(env):
    conn, cfg = env["conn"], env["cfg"]
    scan_all(conn, cfg)
    assert api.recent(conn, days=1)["count"] == 4
    assert {p["project"] for p in api.list_projects(conn)["projects"]} == {"projA", "projB"}
    st = api.stats(conn, cfg)
    assert st["files"] == 4 and st["last_scan"]
    out = export_index(conn, cfg)
    text = open(out, encoding="utf-8").read()
    assert "projA" in text and "檔案總數" in text

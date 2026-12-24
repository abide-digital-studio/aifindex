"""檔案變動只更新那一筆，不可以把整個資料夾重掃；資料夾本身的變動仍要正確。"""
import os
import shutil
import sqlite3
import time

import pytest
from watchdog import events as ev

from aifindex import scanner, watcher
from aifindex.db import connect
from aifindex.scanner import scan_all
from aifindex.watcher import Watcher, _Handler

from conftest import write

BIG = 10_000


def indexed(cfg):
    c = connect(cfg.db_path, readonly=True)
    try:
        return {r[0] for r in c.execute("SELECT path FROM files")}
    finally:
        c.close()


def on_disk(cfg):
    """重新掃一次硬碟得到的正確答案（只讀，不寫索引）。"""
    flt = scanner.PathFilter(cfg)
    return {p for root in cfg.roots for p, _ in scanner.iter_files(root, flt, lambda: None)}


def wait_same(cfg, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if indexed(cfg) == on_disk(cfg):
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def watch(env, monkeypatch):
    """啟動監聽，並記下 scan_tree 掃了哪裡、refresh_path 更新了哪些路徑。"""
    cfg = env["cfg"]
    calls = {"scan": [], "refresh": []}
    real_scan, real_refresh = scanner.scan_tree, scanner.refresh_path

    def spy_scan(conn, c, root, top=None, **kw):
        calls["scan"].append(top or root)
        return real_scan(conn, c, root, top, **kw)

    def spy_refresh(conn, c, path, root=None):
        calls["refresh"].append(path)
        return real_refresh(conn, c, path, root)

    running = []

    def start():
        scan_all(env["conn"], cfg)
        monkeypatch.setattr(scanner, "scan_tree", spy_scan)
        monkeypatch.setattr(watcher, "refresh_path", spy_refresh)
        w = Watcher(cfg)
        w.start()
        running.append(w)
        time.sleep(1.5)  # 等監聽就緒，建立測試檔時的殘留事件也先處理完
        calls["scan"].clear()
        calls["refresh"].clear()
        return calls

    yield start
    for w in running:
        w.stop()


@pytest.fixture
def big(env):
    d = env["root"] + "/big"
    os.makedirs(d)
    for i in range(BIG):
        with open(f"{d}/f{i:05d}.txt", "w") as f:
            f.write("x")
    return d


def test_file_changes_in_big_folder_touch_only_that_file(env, big, watch):
    cfg = env["cfg"]
    calls = watch()

    write(big + "/new.txt", "新增的檔案")
    assert wait_same(cfg)
    os.replace(big + "/new.txt", big + "/renamed.txt")
    assert wait_same(cfg)
    os.remove(big + "/f00001.txt")
    assert wait_same(cfg)
    time.sleep(1.5)

    assert calls["scan"] == []
    assert set(calls["refresh"]) <= {big + "/new.txt", big + "/renamed.txt"}


def test_temp_files_do_not_rescan(env, big, watch):
    calls = watch()
    for i in range(20):
        write(f"{big}/t{i}.lock", "x")
        os.remove(f"{big}/t{i}.lock")
        time.sleep(0.1)
    assert wait_same(env["cfg"])
    time.sleep(1.5)
    assert calls["scan"] == []


def test_folder_changes_still_correct(env, watch, tmp_path):
    cfg, root = env["cfg"], env["root"]
    outside = tmp_path / "outside"
    for i in range(30):
        write(f"{outside}/sub/deep/o{i}.txt", "外面搬進來")
    watch()

    for i in range(30):
        write(f"{root}/made/a/b/n{i}.txt", "新資料夾")
    assert wait_same(cfg)
    shutil.move(str(outside), root + "/moved-in")
    assert wait_same(cfg)
    os.rename(root + "/moved-in", root + "/renamed")
    assert wait_same(cfg)
    shutil.copytree(root + "/renamed", root + "/copied")
    assert wait_same(cfg)
    shutil.move(root + "/renamed", str(tmp_path / "moved-out"))
    assert wait_same(cfg)
    shutil.rmtree(root + "/made")
    assert wait_same(cfg)
    assert not any("/made/" in p or "/renamed/" in p for p in indexed(cfg))
    assert sum("/copied/" in p for p in indexed(cfg)) == 30


def test_replace_over_existing_file_keeps_it(env, watch):
    """很多程式存檔時先寫暫存檔再蓋過去；不可以把還在的檔案移出索引。"""
    cfg, root = env["cfg"], env["root"]
    watch()
    target = root + "/projA/README.md"
    for i in range(15):
        write(target + ".tmp", f"第 {i} 版")
        os.replace(target + ".tmp", target)
        time.sleep(0.15)
    assert wait_same(cfg)
    time.sleep(1.5)
    assert target in indexed(cfg)


def test_rename_only_changes_case(env, watch):
    cfg, root = env["cfg"], env["root"]
    watch()
    os.rename(root + "/projA/README.md", root + "/projA/readme.md")
    assert wait_same(cfg)
    assert root + "/projA/README.md" not in indexed(cfg)


@pytest.mark.parametrize("cls", ["DirModifiedEvent", "DirAttribEvent"])
def test_folder_modified_event_is_ignored(cls):
    if not hasattr(ev, cls):
        pytest.skip(f"這版 watchdog 沒有 {cls}")
    q = watcher.queue.Queue()
    _Handler(q).on_any_event(getattr(ev, cls)("/x/dir"))
    assert q.empty()


def test_late_deleted_event_for_existing_file(env):
    """蓋過舊檔時，舊檔的刪除事件可能比較晚到；檔案還在就更新，不要移除。"""
    cfg, root = env["cfg"], env["root"]
    scan_all(env["conn"], cfg)
    path = root + "/projA/README.md"
    write(path, "蓋過之後的內容")
    Watcher(cfg).apply([("changed", path, False), ("deleted", path, False)])
    assert indexed(cfg) == on_disk(cfg)
    os.remove(path)
    Watcher(cfg).apply([("deleted", path, False)])
    assert path not in indexed(cfg)


def test_folder_rename_only_changes_case(env, watch):
    cfg, root = env["cfg"], env["root"]
    for i in range(20):
        write(f"{root}/box/a{i % 3}/b/{i}.txt", "x")
    watch()
    os.rename(root + "/box", root + "/BOX")
    assert wait_same(cfg)
    assert not any("/box/" in p for p in indexed(cfg))
    os.rename(root + "/BOX/a0", root + "/BOX/A0")  # 中間那一層
    assert wait_same(cfg)
    assert not any("/a0/" in p for p in indexed(cfg))


def test_folder_moved_away_then_file_takes_its_name(env, watch, tmp_path):
    cfg, root = env["cfg"], env["root"]
    for i in range(20):
        write(f"{root}/swap/i{i}.txt", "x")
    watch()
    os.rename(root + "/swap", tmp_path / "swap-away")
    write(root + "/swap", "現在是檔案")
    assert wait_same(cfg)
    assert root + "/swap" in indexed(cfg)
    os.remove(root + "/swap")
    os.rename(tmp_path / "swap-away", root + "/swap")
    assert wait_same(cfg)
    assert root + "/swap" not in indexed(cfg)


def test_file_replaces_folder_keeps_similar_names(env):
    """只清掉同名資料夾底下的舊資料，名稱相近的不能誤刪。"""
    cfg, root = env["cfg"], env["root"]
    for n in ("same/1.txt", "same2/1.txt", "same.txt", "same-x/1.txt"):
        write(f"{root}/{n}", "x")
    scan_all(env["conn"], cfg)
    shutil.rmtree(root + "/same")
    write(root + "/same", "現在是檔案")
    Watcher(cfg).apply([("changed", root + "/same", False)])
    assert indexed(cfg) == on_disk(cfg)


def test_many_replaced_files_list_each_folder_once(env, monkeypatch):
    """一次蓋過很多檔時，每個資料夾只列一次，不能每個檔都重列。"""
    cfg, root = env["cfg"], env["root"]
    paths = [f"{root}/many/sub/f{i}.txt" for i in range(300)]
    for p in paths:
        write(p, "x")
    scan_all(env["conn"], cfg)
    listed = []
    real = os.listdir
    monkeypatch.setattr(watcher.os, "listdir", lambda p=".": listed.append(str(p)) or real(p))
    Watcher(cfg).apply([("deleted", p, False) for p in paths])
    assert len(listed) <= 3 and len(set(listed)) == len(listed)
    assert indexed(cfg) == on_disk(cfg)


@pytest.mark.parametrize("how", ["write", "replace"])
def test_write_with_different_case_updates_real_name(env, watch, how):
    """用大小寫不同的名稱寫入既有的檔，要更新硬碟上真正的那一筆，不能多一筆。"""
    cfg, root = env["cfg"], env["root"]
    real = root + "/Mixed/Sub/Report.txt"
    write(real, "舊內容")
    if not os.path.exists(root + "/mixed/sub/report.TXT"):
        pytest.skip("這個檔案系統分大小寫")
    watch()
    if how == "write":
        write(root + "/mixed/sub/report.TXT", "比較長的新內容")
    else:
        write(root + "/incoming.txt", "比較長的新內容")
        os.replace(root + "/incoming.txt", root + "/mixed/sub/report.TXT")
    assert wait_same(cfg)

    def size_ok():
        name = next(p for p in on_disk(cfg) if p.lower() == real.lower())
        c = connect(cfg.db_path, readonly=True)
        try:
            row = c.execute("SELECT size FROM files WHERE path = ?", (name,)).fetchone()
        finally:
            c.close()
        return row and row[0] == os.path.getsize(name)

    end = time.time() + 15
    while time.time() < end and not size_ok():
        time.sleep(0.2)
    assert size_ok()
    assert sum(p.lower() == real.lower() for p in indexed(cfg)) == 1


def test_many_new_files_list_each_folder_once(env, monkeypatch):
    cfg, root = env["cfg"], env["root"]
    scan_all(env["conn"], cfg)
    paths = [f"{root}/many/sub/f{i}.txt" for i in range(300)]
    for p in paths:
        write(p, "x")
    listed = []
    real = os.listdir
    monkeypatch.setattr(watcher.os, "listdir", lambda p=".": listed.append(str(p)) or real(p))
    w = Watcher(cfg)
    w.apply([("changed", p, False) for p in paths])
    assert len(listed) <= 3 and len(set(listed)) == len(listed)
    assert indexed(cfg) == on_disk(cfg)
    listed.clear()
    w.apply([("changed", p, False) for p in paths])  # 已經在索引裡的不用再列
    assert listed == []


def test_file_gone_midway_does_not_drop_the_batch(env, monkeypatch):
    """檔案在確認存在之後才消失：移除它，同一批其他變動照樣處理。"""
    cfg, root = env["cfg"], env["root"]
    gone = root + "/a/gone.lock"
    paths = [gone] + [f"{root}/a/n{i}.txt" for i in range(50)]
    for p in paths:
        write(p, "x")
    real = os.path.isfile

    def isfile(p):
        r = real(p)
        if r and str(p) == gone:
            os.remove(p)
        return r

    monkeypatch.setattr(scanner.os.path, "isfile", isfile)
    Watcher(cfg).apply([("changed", p, False) for p in paths])
    monkeypatch.undo()
    got = indexed(cfg)
    assert gone not in got and set(paths[1:]) <= got


def test_one_bad_path_does_not_drop_the_batch(env, monkeypatch):
    cfg, root = env["cfg"], env["root"]
    paths = [f"{root}/a/n{i}.txt" for i in range(10)]
    for p in paths:
        write(p, "x")
    real = watcher.refresh_path

    def refresh(conn, c, path, r=None):
        if path == paths[3]:
            raise PermissionError(path)
        return real(conn, c, path, r)

    monkeypatch.setattr(watcher, "refresh_path", refresh)
    w = Watcher(cfg)
    w.apply([("changed", p, False) for p in paths])
    assert set(paths) - indexed(cfg) == {paths[3]}
    assert w.q.empty()


@pytest.mark.parametrize("where", ["connect", "refresh"])
def test_busy_database_keeps_unfinished_changes(env, monkeypatch, where):
    """資料庫忙碌時，還沒處理的變動要放回去，之後補上。"""
    cfg, root = env["cfg"], env["root"]
    paths = [f"{root}/a/n{i}.txt" for i in range(10)]
    for p in paths:
        write(p, "x")
    monkeypatch.setattr(watcher, "RETRY_SECONDS", 0)
    w = Watcher(cfg)

    def busy(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    if where == "connect":
        monkeypatch.setattr(watcher, "connect", busy)
        left = 10
    else:
        real = watcher.refresh_path
        monkeypatch.setattr(watcher, "refresh_path", lambda c, g, p, r=None: busy() if p == paths[4] else real(c, g, p, r))
        left = 6
    w.apply([("changed", p, False) for p in paths])
    assert w.q.qsize() == left
    monkeypatch.undo()
    monkeypatch.setattr(watcher, "RETRY_SECONDS", 0)
    os.remove(paths[9])  # 等待重試時又被刪掉
    w.apply([w.q.get() for _ in range(left)])
    assert set(paths[:9]) <= indexed(cfg) and paths[9] not in indexed(cfg)
    assert w.q.empty()

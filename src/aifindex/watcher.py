"""即時監聽：檔案變動後約 1 秒更新索引，並定期做全量校正。

整個程式只有這一個寫入者在持續寫入；AI 透過 MCP 寫入時用短交易，
搭配 WAL 與 busy_timeout，不會互相卡死。
"""

from __future__ import annotations

import errno
import logging
import os
import queue
import sqlite3
import sys
import threading
import time
import unicodedata

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from .config import Config, make_private_dir
from .db import connect, scrub
from .exporter import export_index
from .identity import APP_NAME
from .paths import find_root, norm_path
from .scanner import PathFilter, refresh_path, remove_path, scan_all

log = logging.getLogger(f"{APP_NAME}.watch")
DEBOUNCE_SECONDS = 1.0
RETRY_SECONDS = 5.0  # 資料庫忙碌時，隔多久再試
DEGRADED_RECONCILE_HOURS = 1.0

INOTIFY_HINT = f"""Linux 的 inotify 監聽數量不足，無法即時監聽整個資料夾。
目前改為每小時全量校正一次（索引仍會更新，只是不即時）。要恢復即時監聽，請執行：
  echo fs.inotify.max_user_watches=524288 | sudo tee /etc/sysctl.d/90-{APP_NAME}.conf
  sudo sysctl --system
或縮小設定檔 roots 的範圍，然後重新啟動 {APP_NAME}。"""


class SingleInstanceLock:
    """確保同一個資料庫只有一個監聽程式（避免 start 腳本與開機自動啟動重複執行）。"""

    def __init__(self, path: str):
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        make_private_dir(os.path.dirname(self.path) or ".")
        fh = os.fdopen(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600), "r+")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fh.seek(0)
                fh.truncate()
                fh.write(str(os.getpid()))
                fh.flush()
        except OSError:
            fh.close()
            return False
        self.fh = fh
        return True

    def release(self) -> None:
        if self.fh:
            try:
                if os.name == "nt":
                    import msvcrt

                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            self.fh.close()
            self.fh = None


class _Handler(FileSystemEventHandler):
    def __init__(self, q: "queue.Queue[tuple[str, str, bool]]"):
        self.q = q

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.event_type in ("opened", "closed_no_write"):
            return
        # 底下有檔案新增、刪除、改名時，系統會另外送「上層資料夾有變動」。檔案自己的事件已經處理了，
        # 這種事件不能處理，否則每次都會把整個資料夾重掃一遍。
        if event.is_directory and event.event_type not in ("created", "moved", "deleted"):
            return
        src = norm_path(event.src_path)
        if event.event_type == "moved":
            self.q.put(("deleted", src, event.is_directory))
            self.q.put(("changed", norm_path(event.dest_path), event.is_directory))
        elif event.event_type == "deleted":
            self.q.put(("deleted", src, event.is_directory))
        else:
            self.q.put(("changed", src, event.is_directory))


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _actual_path(path: str, root: str, listed: dict[str, set[str]]) -> str | None:
    """硬碟上實際的路徑，不存在就回傳 None。

    macOS、Windows 找檔案不分大小寫，事件給的名稱可能和硬碟上的不同，所以 root 底下每一層都要比對。
    listed 記住同一批裡列過的資料夾，一次變動很多檔時才不會每個檔都重列。
    """
    if not os.path.lexists(path):
        return None
    if sys.platform not in ("darwin", "win32"):
        return path
    cur = root
    for name in path[len(root):].strip("/").split("/") if path != root else ():
        if cur not in listed:
            try:
                listed[cur] = set(os.listdir(cur))
            except OSError:
                return None
        if name not in listed[cur]:
            key = _name_key(name)
            name = next((n for n in listed[cur] if _name_key(n) == key), None)
            if name is None:
                return None
        cur = f"{cur.rstrip('/')}/{name}"
    return cur


class Watcher:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.q: "queue.Queue[tuple[str, str, bool]]" = queue.Queue()
        self.stop_event = threading.Event()
        self.flt = PathFilter(cfg)
        self.observer = Observer()
        self.applied = 0
        self.live = False  # 是否成功啟用即時監聽

    def _relevant(self, path: str) -> str | None:
        root = find_root(path, self.cfg.roots)
        if root is None or self.flt.skip_path(path, root):
            return None
        return root

    def apply(self, events: list[tuple[str, str, bool]]) -> int:
        """把累積的事件合併後寫入索引（同一路徑只處理最後狀態）。"""
        latest: dict[str, tuple[str, bool]] = {}
        for kind, path, is_dir in events:
            latest[path] = (kind, is_dir)
        listed: dict[str, set[str]] = {}
        done: set[str] = set()
        todo = [(kind, path, is_dir) for path, (kind, is_dir) in latest.items()]
        try:
            conn = connect(self.cfg.db_path)
        except sqlite3.OperationalError as e:
            self._put_back(todo, e)
            return 0
        n = 0
        try:
            for i, (kind, path, _) in enumerate(todo):
                try:
                    n += self._apply_one(conn, kind, path, listed, done)
                except sqlite3.OperationalError as e:
                    conn.rollback()
                    self._put_back(todo[i:], e)
                    break
                except (OSError, UnicodeError, ValueError) as e:  # 一個檔出錯只跳過它，其他照樣處理
                    conn.rollback()
                    log.warning("略過 %s：%s", path, e)
            if n:
                scrub(conn)
        finally:
            conn.close()
        self.applied += n
        return n

    def _apply_one(self, conn: sqlite3.Connection, kind: str, path: str, listed: dict[str, set[str]], done: set[str]) -> int:
        root = self._relevant(path)
        if root is None:
            return 0
        n = 0
        # 已經在索引裡的路徑，名稱就是對的，不必再查
        known = kind != "deleted" and conn.execute("SELECT 1 FROM files WHERE path = ?", (path,)).fetchone()
        actual = path if known else _actual_path(path, root, listed)
        if actual != path:
            n += 1 if remove_path(conn, path) else 0
        # 用新檔蓋過舊檔時，舊檔的刪除事件可能比較晚到；檔案還在就當成有變動。同一批裡每個檔更新一次就好
        if actual and actual not in done:
            if refresh_path(conn, self.cfg, actual, root) != "skipped":
                n += 1
            done.add(actual)
        return n

    def _put_back(self, events: list[tuple[str, str, bool]], error: Exception) -> None:
        """還沒處理的變動放回佇列，等一下再試。處理時看的是檔案當時的狀態，順序不影響結果。"""
        log.warning("資料庫暫時不能寫入（%s），%d 筆變動稍後再試", error, len(events))
        for e in events:
            self.q.put(e)
        self.stop_event.wait(RETRY_SECONDS)

    def _worker(self) -> None:
        while not self.stop_event.is_set():
            try:
                first = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            batch = [first]
            deadline = time.time() + DEBOUNCE_SECONDS
            while time.time() < deadline:
                try:
                    batch.append(self.q.get(timeout=max(0.05, deadline - time.time())))
                except queue.Empty:
                    break
            try:
                n = self.apply(batch)
                if n:
                    log.info("已更新 %d 筆索引", n)
            except Exception:  # 監聽程式不能因單一錯誤停止
                log.exception("更新索引失敗")

    def reconcile(self) -> None:
        conn = connect(self.cfg.db_path)
        try:
            s = scan_all(conn, self.cfg)
            log.info("全量校正完成：新增 %d、更新 %d、移除 %d（%.1f 秒）", s.added, s.updated, s.removed, s.seconds)
            export_index(conn, self.cfg)
        finally:
            conn.close()

    def start(self) -> None:
        for root in self.cfg.roots:
            try:
                self.observer.schedule(_Handler(self.q), root, recursive=True)
            except OSError as e:
                log.warning("無法監聽 %s：%s", root, e)
        try:
            self.observer.start()
            self.live = True
        except OSError as e:
            if sys.platform.startswith("linux") and e.errno in (errno.ENOSPC, errno.EMFILE):
                log.warning(INOTIFY_HINT)
            else:
                log.warning("無法啟用即時監聽（%s），改為每小時全量校正", e)
            try:  # 停掉已啟動的部分，丟棄啟動失敗的 observer
                self.observer.stop()
            except Exception:
                pass
            self.observer = Observer()
        threading.Thread(target=self._worker, name=f"{APP_NAME}-writer", daemon=True).start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.observer.is_alive():
            self.observer.stop()
            self.observer.join(timeout=5)

    def run_forever(self) -> None:
        if threading.current_thread() is threading.main_thread():
            import signal

            # launchd／systemd 停止服務時送 SIGTERM，讓程式正常收尾
            signal.signal(signal.SIGTERM, lambda *_: self.stop_event.set())
        self.start()
        hours = float(self.cfg.reconcile_hours)
        if not self.live:
            hours = min(hours, DEGRADED_RECONCILE_HOURS) if hours > 0 else DEGRADED_RECONCILE_HOURS
        interval = max(0.0, hours) * 3600
        next_reconcile = time.time() + interval if interval else float("inf")
        try:
            while not self.stop_event.is_set():
                time.sleep(1)
                if time.time() >= next_reconcile:
                    self.reconcile()
                    next_reconcile = time.time() + interval
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

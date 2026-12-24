"""隱私和權限：這裡的測試有一個沒過，就不能發布。全部用假的家目錄和假密碼。"""

import asyncio
import json
import os
import re
import stat
import sys
import time

import pytest

from aifindex import api, cli, setup_wizard
from aifindex.config import load_config, write_config
from aifindex.db import connect
from aifindex.scanner import refresh_path, scan_all
from aifindex.sensitive import looks_sensitive
from aifindex.tools import TOOLS, call_tool
from aifindex.watcher import Watcher

from conftest import write

FAKE = "FAKEPW-1234"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX 權限與捷徑")

# 資安檢查時，舊版預設值會收進內容的 13 個檔
FAKE_SECRETS = {
    "Desktop/密碼.txt": f"網銀密碼：{FAKE}",
    "Desktop/帳密.txt": f"帳號 me 密碼 {FAKE}",
    "Desktop/key.txt": f"{FAKE}",
    "Desktop/password.txt": f"{FAKE}",
    "Documents/身分證.txt": f"身分證字號 A1{'2' * 8} {FAKE}",
    ".config/gh/hosts.yml": f"github.com:\n  oauth_token: {FAKE}",
    ".config/gcloud/application_default_credentials.json": json.dumps({"refresh_token": FAKE}),
    ".claude/.credentials.json": json.dumps({"accessToken": FAKE}),
    ".codex/auth.json": json.dumps({"access_token": FAKE}),
    ".gemini/oauth_creds.json": json.dumps({"access_token": FAKE}),
    ".docker/config.json": json.dumps({"auths": {"x": {"auth": FAKE}}}),
    "Work/docker-compose.yml": f"services:\n  db:\n    environment:\n      DB_PASSWORD: {FAKE}",
    "Work/登入資料.md": f"# 登入資料\n密碼：{FAKE}",
}
# 安裝實測時讀得到內容的檔名
MORE_NAMES = ("網銀帳號.txt", "API金鑰.md", "token.txt", "passwords.txt", "password.csv", "service-account.json",
              "wallet-seed.txt", ".netrc", "my_secret.txt", ".env", "prod.env", "id_rsa", "credentials.json", "a.pem",
              "護照影本.jpg", "ＰＡＳＳＷＯＲＤ.txt", "Password備份.docx", ".claude.json", ".zsh_history")


@pytest.fixture
def secrets_home(fake_home):
    for rel, text in FAKE_SECRETS.items():
        write(str(fake_home / rel), text)
    for name in MORE_NAMES:
        write(str(fake_home / "Desktop" / name), FAKE)
    write(str(fake_home / "Work" / "採購合約.md"), "# 採購合約\n付款條件分三期")
    return fake_home


def answer(monkeypatch, *replies):
    """模擬使用者在終端機依序輸入。回答用完就當成按 Ctrl+D。"""
    it = iter(replies)

    def fake_input(prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)


def summaries(cfg):
    conn = connect(cfg.db_path, readonly=True)
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT path, summary FROM files")}
    finally:
        conn.close()


def assert_no_secret_on_disk(cfg):
    folder = cfg.db_dir
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), "rb") as f:
            assert FAKE.encode() not in f.read(), name


# ---------- 第一次執行 ----------

def test_enter_quits_without_scanning(secrets_home, monkeypatch, capsys):
    answer(monkeypatch, "")
    assert cli.main(["start", "--once"]) == 0
    assert "沒有掃描任何檔案" in capsys.readouterr().out
    cfg = load_config()
    assert cfg.roots == [] and not os.path.exists(cfg.db_path) and cfg.source.startswith("(")


def test_no_terminal_means_no_scan(secrets_home, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert cli.main(["start", "--once"]) == 1
    assert "--root" in capsys.readouterr().err
    assert not os.path.exists(load_config().db_path)


@pytest.mark.parametrize("cmd", (["scan"], ["watch"]))
def test_scan_needs_a_chosen_folder(secrets_home, cmd):
    assert cli.main(cmd) == 1
    assert not os.path.exists(load_config().db_path)


def test_broad_folder_needs_second_confirmation(secrets_home, monkeypatch, capsys):
    home, work = str(secrets_home), str(secrets_home / "Work")
    answer(monkeypatch, home, "", work, "")  # 選家目錄 → 不確定 → 改選工作資料夾 → 不存內容
    assert cli.main(["init"]) == 0
    assert "範圍很大" in capsys.readouterr().out
    assert [os.path.basename(r) for r in load_config().roots] == ["Work"]


@pytest.mark.parametrize("broad", ("~", "/", "~/.."))
def test_broad_folder_refused_in_scripts(secrets_home, broad, capsys):
    assert cli.main(["init", "--root", broad]) == 1
    assert "--allow-broad" in capsys.readouterr().err
    assert load_config().roots == []


def test_hidden_folder_cannot_be_chosen(secrets_home, monkeypatch):
    assert cli.main(["init", "--root", str(secrets_home / ".codex")]) == 1
    # 直接改設定檔也一樣
    cfg_path = write_config([str(secrets_home / "Work")])
    text = cfg_path.read_text(encoding="utf-8").replace("Work", ".codex")
    cfg_path.write_text(text, encoding="utf-8")
    cfg = load_config()
    assert cfg.roots == [] and len(cfg.rejected_roots) == 1


def test_system_folder_cannot_be_chosen_but_cloud_can(fake_home):
    from aifindex.config import Config

    ok = ["Library/CloudStorage/Drive", "Library/Mobile Documents/Docs", "Work"]
    bad = ["Library", "Library/Keychains", "AppData/Roaming", "Work/.git"]
    for d in ok + bad:
        (fake_home / d).mkdir(parents=True, exist_ok=True)
    cfg = Config(roots=[str(fake_home / d) for d in ok + bad])
    assert len(cfg.roots) == len(ok) and len(cfg.rejected_roots) == len(bad)


def test_wizard_input_cleanup():
    assert setup_wizard.clean_input("'/a/b c'") == "/a/b c"
    if sys.platform != "win32":
        assert setup_wizard.clean_input("/a/b\\ c ") == "/a/b c"


# ---------- 硬性條件 1～5 ----------

def test_fresh_install_stores_no_content(secrets_home, monkeypatch, capsys):
    """全新安裝、什麼都沒改，連整個家目錄都選了：收進內容的要是 0 個，搜「密碼」拿不到內容。"""
    answer(monkeypatch, str(secrets_home), "y", "")  # 家目錄 → 確定 → 第二題直接按 Enter
    assert cli.main(["start", "--once"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"\S*/\S*aifindex\S* mcp-config", out)  # 提示的指令有完整路徑
    cfg = load_config()
    assert cfg.store_summary is False
    rows = summaries(cfg)
    assert any(p.endswith("採購合約.md") for p in rows)
    assert all(s == "" for s in rows.values())
    for q in ("密碼", "密", "password", FAKE, "token", "帳"):
        r = call_tool("search_files", {"query": q}, cfg)
        assert all(not x["summary"] for x in r["results"]), q
    assert FAKE not in json.dumps(call_tool("run_sql", {"sql": "SELECT * FROM files"}, cfg), ensure_ascii=False)
    assert_no_secret_on_disk(cfg)


def test_secret_files_never_store_content_even_when_enabled(secrets_home, monkeypatch):
    """使用者開啟「存文字檔開頭」時，這些檔案的內容還是 0 個。"""
    answer(monkeypatch, str(secrets_home), "y", "y")
    assert cli.main(["start", "--once"]) == 0
    cfg = load_config()
    assert cfg.store_summary is True
    rows = {os.path.relpath(p, cfg.roots[0]).replace("\\", "/"): s for p, s in summaries(cfg).items()}
    assert "付款條件" in rows["Work/採購合約.md"]  # 一般檔案照常存
    assert rows["Work/docker-compose.yml"] == "" and rows["Work/登入資料.md"] == ""  # 檔名看不出來，靠內容檢查
    assert set(rows) == {"Work/採購合約.md", "Work/docker-compose.yml", "Work/登入資料.md"}  # 其他連檔名都不進索引
    assert call_tool("search_files", {"query": "密碼"}, cfg)["count"] == 0
    assert_no_secret_on_disk(cfg)


def test_git_credentials_never_indexed(env):
    """Git 的登入檔是明碼。掃描、監聽、改名、手動加入，每一條路都不能收錄，連檔名也不行。"""
    cfg, conn, root = env["cfg"], env["conn"], env["root"]
    secret = "https://someone:fake-login-value@example.com"
    paths = [root + "/.git-credentials", root + "/projA/.git-credentials"]
    write(root + "/projA/plain.txt", "一般筆記")
    for p in paths:
        write(p, secret)

    def clean():
        rows = [r[0] for r in conn.execute("SELECT path FROM files")]
        assert rows and not any("git-credentials" in p.lower() for p in rows)
        for f in os.listdir(cfg.db_dir):
            with open(os.path.join(cfg.db_dir, f), "rb") as fh:
                data = fh.read()
            assert b"fake-login-value" not in data and b"git-credentials" not in data, f

    scan_all(conn, cfg)
    clean()
    w = Watcher(cfg)
    w.apply([("changed", p, False) for p in paths])
    clean()
    for p in paths:
        assert refresh_path(conn, cfg, p) == "skipped"
        try:
            api.add_path(conn, cfg, p)
        except (ValueError, FileNotFoundError, PermissionError):
            pass
    clean()
    # 原本已收錄的檔改名成登入檔，舊的那筆也要移除
    write(root + "/projA/plain.txt", secret)
    os.replace(root + "/projA/plain.txt", paths[1])
    w.apply([("deleted", root + "/projA/plain.txt", False), ("changed", paths[1], False)])
    clean()
    assert not any(p.endswith("plain.txt") for (p,) in conn.execute("SELECT path FROM files"))


def test_user_excludes_only_add_to_builtin(secrets_home):
    path = write_config([str(secrets_home)], store_summary=True)
    text = path.read_text(encoding="utf-8")
    text = text.replace("exclude_files = []", 'exclude_files = ["*合約*"]').replace(
        "exclude_dirs = []", 'exclude_dirs = ["Private"]')
    path.write_text(text, encoding="utf-8")
    write(str(secrets_home / "Private" / "a.md"), "x")
    cfg = load_config()
    conn = connect(cfg.db_path)
    scan_all(conn, cfg)
    conn.close()
    names = {os.path.basename(p) for p in summaries(cfg)}
    assert names == {"docker-compose.yml", "登入資料.md"}  # 自己加的和內建的都有效


@pytest.mark.parametrize("bad", ('store_summary = "false"', 'exclude_files = "*.md"', "roots = [1]"))
def test_wrong_config_types_stop_with_message(fake_home, bad):
    p = fake_home / "c.toml"
    p.write_text(bad, encoding="utf-8")
    assert cli.main(["--config", str(p), "scan"]) == 1


@pytest.mark.parametrize("text", (
    "sk-" + "a" * 30, "ghp_" + "a" * 36, "AKIA" + "A" * 16, "-----BEGIN RSA " + "PRIVATE KEY-----",
    "DB_PASSWORD=x", "api_key: abc", '"client_secret": "x"', "postgres://u:p" + "w@host/db", "密碼是 abc",
    "身分證 A1" + "2" * 8, "Authorization: Bearer " + "a" * 24, "ＰＡＳＳＷＯＲＤ：x"))
def test_sensitive_content_detected(text):
    assert looks_sensitive("前面的文字\n" + text)


@pytest.mark.parametrize("text", ("採購合約，分三期付款", "def hello(): return 1", "會議紀錄 https://example.com/a?b=1"))
def test_normal_content_not_flagged(text):
    assert not looks_sensitive(text)


def test_secret_after_stored_part_is_still_checked(env):
    write(env["root"] + "/projA/long.md", "一般文字 " * 200 + "密碼：" + FAKE)
    scan_all(env["conn"], env["cfg"])
    assert api.get_file(env["conn"], env["root"] + "/projA/long.md")["summary"] == ""


# ---------- 給 AI 的工具 ----------

def test_ai_is_read_only_by_default(env, capsys):
    cfg, p = env["cfg"], env["root"] + "/projA/README.md"
    scan_all(env["conn"], cfg)
    for name in (t["name"] for t in TOOLS if t["write"]):
        assert "PermissionError" in call_tool(name, {"path": p}, cfg)["error"]
        with pytest.raises(SystemExit):
            cli.main(["--config", env["cfg_path"], "call", name, f"path={p}"])
    assert api.get_file(env["conn"], p)

    from aifindex.mcp_server import build_server, instructions

    names = {t.name for t in asyncio.run(build_server(env["cfg_path"]).list_tools())}
    assert names == {t["name"] for t in TOOLS if not t["write"]}
    assert "remove_from_index" not in instructions(False) and "remove_from_index" in instructions(True)


@posix_only
def test_add_only_inside_chosen_folders(env, tmp_path):
    cfg, root = env["cfg"], env["root"]
    outside = tmp_path / "outside"
    write(str(outside / "data.md"), FAKE)
    os.symlink(outside, root + "/link-dir")
    os.symlink(outside / "data.md", root + "/link.md")
    for p in (str(outside / "data.md"), root + "/link-dir", root + "/link-dir/data.md", root + "/link.md",
              root + "/../outside/data.md", str(tmp_path), "/"):
        r = call_tool("add_to_index", {"path": p}, cfg, allow_write=True)
        assert "PermissionError" in r["error"], p
    assert summaries(cfg) == {}
    # 範圍內、但在排除清單裡的也加不進去
    r = call_tool("add_to_index", {"path": root + "/projA/.env"}, cfg, allow_write=True)
    assert r["action"] == "skipped" and summaries(cfg) == {}


@posix_only
def test_symlinks_never_followed(env, tmp_path):
    """掃描和監聽都不跟著捷徑走。"""
    outside = tmp_path / "outside"
    write(str(outside / "data.md"), FAKE)
    os.symlink(outside / "data.md", env["root"] + "/link.md")
    os.symlink(outside, env["root"] + "/link-dir")
    scan_all(env["conn"], env["cfg"])
    for p in ("/link.md", "/link-dir", "/link-dir/data.md"):
        assert refresh_path(env["conn"], env["cfg"], env["root"] + p) == "skipped"
    assert not any("/link" in p for p in summaries(env["cfg"]))
    assert_no_secret_on_disk(env["cfg"])


def test_run_sql_time_limit(env):
    scan_all(env["conn"], env["cfg"])
    endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n) SELECT count(*) FROM n"
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="已中止"):
        api.run_sql(env["cfg"].db_path, endless, timeout=0.5)
    assert time.monotonic() - t0 < 3
    assert api.SQL_TIMEOUT_SECONDS == 3


# ---------- 真的清掉 ----------

SECRET_TEXT = "藍鯨企鵝長頸鹿 zebra-quokka-narwhal"


def traces(cfg):
    """資料庫檔和暫存檔裡還找得到的片段。FTS 存的是 3 個字一組，所以也用 3 個字找。"""
    data = b""
    for ext in ("", "-wal"):
        if os.path.exists(cfg.db_path + ext):
            with open(cfg.db_path + ext, "rb") as f:
                data += f.read()
    parts = [SECRET_TEXT, "藍鯨企", "鵝長頸", "quokka", "narwhal", "qqu", "okk", "zeb"]
    return [p for p in parts if p.encode() in data]


@pytest.mark.parametrize("how", ("remove", "delete_file", "edit_file", "turn_off", "rebuild"))
def test_removed_content_is_really_gone(env, how, monkeypatch):
    cfg, conn, root = env["cfg"], env["conn"], env["root"]
    p = root + "/projA/animals.md"
    for i in range(200):  # 夠多的資料，FTS 才會分成好幾段
        write(f"{root}/projC/{i}.md", f"第 {i} 份普通文件")
    write(p, SECRET_TEXT)
    scan_all(conn, cfg)
    assert SECRET_TEXT in traces(cfg)
    if how == "remove":
        api.remove(conn, p)
    elif how == "delete_file":
        os.remove(p)
        scan_all(conn, cfg)
    elif how == "edit_file":
        write(p, "改成別的內容")
        scan_all(conn, cfg)
    elif how == "turn_off":
        cfg.store_summary = False
        scan_all(conn, cfg)
        assert all(s == "" for s in summaries(cfg).values())
    else:
        conn.close()
        assert cli.main(["--config", env["cfg_path"], "rebuild", "--no-scan", "--yes"]) == 0
        assert summaries(cfg) == {}
    assert traces(cfg) == []


def test_removed_content_is_gone_on_old_sqlite(env, monkeypatch):
    """舊版 SQLite 沒有 FTS5 secure-delete，改用合併片段的方式清掉。"""
    from aifindex import db

    cfg, conn = env["cfg"], env["conn"]
    conn.execute("INSERT INTO files_fts(files_fts, rank) VALUES('secure-delete', 0)")
    conn.commit()
    monkeypatch.setattr(db, "FTS_SECURE_DELETE", False)
    p = env["root"] + "/projA/animals.md"
    write(p, SECRET_TEXT)
    scan_all(conn, cfg)
    assert SECRET_TEXT in traces(cfg)
    api.remove(conn, p)
    assert traces(cfg) == []


def test_rebuild_asks_first_and_rescans(env, monkeypatch, capsys):
    scan_all(env["conn"], env["cfg"])
    n = len(summaries(env["cfg"]))
    answer(monkeypatch, "")
    with pytest.raises(SystemExit):
        cli.main(["--config", env["cfg_path"], "rebuild"])
    assert len(summaries(env["cfg"])) == n
    api.update_info(env["conn"], env["root"] + "/projA/README.md", add_tags=["舊標籤"])
    answer(monkeypatch, "y")
    assert cli.main(["--config", env["cfg_path"], "rebuild"]) == 0
    assert len(summaries(env["cfg"])) == n
    conn = connect(env["cfg"].db_path, readonly=True)
    assert api.search(conn, "舊標籤")["count"] == 0 and api.search(conn, "合約管理")["count"] == 1
    conn.close()


@pytest.mark.parametrize("interrupted", (False, True))
def test_turning_content_on_rereads_files(env, interrupted):
    env["cfg"].store_summary = False
    scan_all(env["conn"], env["cfg"])
    if interrupted:  # 上次沒掃完，就沒有這筆紀錄
        env["conn"].execute("DELETE FROM meta WHERE key = 'content_mode'")
    assert api.search(env["conn"], "合約管理")["count"] == 0
    env["cfg"].store_summary = True
    scan_all(env["conn"], env["cfg"])
    assert api.search(env["conn"], "合約管理")["count"] == 1


# ---------- 檔案權限、和別的東西分開 ----------

@posix_only
def test_file_permissions(secrets_home):
    old = os.umask(0o022)
    try:
        assert cli.main(["start", "--once", "--root", str(secrets_home / "Work")]) == 0
        cfg = load_config()
        conn = connect(cfg.db_path)  # 開著連線，-wal 和 -shm 才會在
        conn.execute("UPDATE files SET note = 'x'")
        conn.commit()
        assert stat.S_IMODE(os.stat(cfg.db_dir).st_mode) == 0o700
        names = os.listdir(cfg.db_dir)
        assert {"config.toml", "index.db", "index.db-wal", "INDEX.md"} <= set(names)
        for n in names:
            assert stat.S_IMODE(os.stat(os.path.join(cfg.db_dir, n)).st_mode) == 0o600, n
        conn.close()
    finally:
        os.umask(old)


@posix_only
def test_too_open_files_are_fixed(env):
    cfg = env["cfg"]
    os.chmod(cfg.db_path, 0o644)
    os.chmod(cfg.db_dir, 0o755)
    connect(cfg.db_path).close()
    assert stat.S_IMODE(os.stat(cfg.db_path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(cfg.db_dir).st_mode) == 0o700


@posix_only
def test_existing_folder_permissions_untouched(env, tmp_path):
    """資料庫放在使用者自己的資料夾時，只保護資料庫檔，不改那個資料夾的權限。"""
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    os.chmod(shared, 0o755)
    connect(str(shared / "index.db")).close()
    assert stat.S_IMODE(os.stat(shared).st_mode) == 0o755
    assert stat.S_IMODE(os.stat(shared / "index.db").st_mode) == 0o600


def test_own_install_folder_is_not_indexed():
    from aifindex.config import Config
    from aifindex.scanner import PathFilter

    repo = os.path.dirname(os.path.dirname(os.path.realpath(__file__))).replace("\\", "/")
    flt = PathFilter(Config(roots=[os.path.dirname(repo)]))
    if os.path.isdir(repo + "/src/aifindex"):
        assert flt.skip_dir(os.path.basename(repo), repo)
        assert flt.skip_path(repo + "/README.md", os.path.dirname(repo))

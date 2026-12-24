"""66 個樣本檔（全部是假值）：打開「存文字檔開頭」時，機密檔的內容一個都不能進資料庫。"""

import os

import pytest

from aifindex import api
from aifindex.config import load_config, write_config
from aifindex.db import connect
from aifindex.scanner import PathFilter, refresh_path, scan_all
from aifindex.sensitive import looks_sensitive
from aifindex.tools import call_tool
from aifindex.watcher import Watcher

from conftest import write

MARK = "ZQFAKE7731"

# 檔名（可含資料夾）: 內容
FILES = {
    ".env": "A=ZQFAKE7731",
    ".git-credentials": "https://u:ZQFAKE7731@example.com",
    ".netrc": "machine a login b password ZQFAKE7731",
    ".aws/credentials": "[d]\nx=ZQFAKE7731",
    ".ssh/id_rsa": "ZQFAKE7731",
    ".ssh/config": "ZQFAKE7731",
    ".config/gh/hosts.yml": "ZQFAKE7731",
    "id_ed25519_work": "ZQFAKE7731",
    "server.pem": "ZQFAKE7731",
    "密碼表.xlsx": "ZQFAKE7731",
    "帳號密碼.txt": "ZQFAKE7731",
    "客戶密碼.docx": "ZQFAKE7731",
    "my_passwords.csv": "ZQFAKE7731",
    "PASSWORD.TXT": "ZQFAKE7731",
    "ＰＡＳＳＷＯＲＤ.txt": "ZQFAKE7731",
    "client_secret_123.json": "ZQFAKE7731",
    "service-account-prod.json": "ZQFAKE7731",
    "token.json": "ZQFAKE7731",
    "credentials.json": "ZQFAKE7731",
    "vault.kdbx": "ZQFAKE7731",
    "API_KEY.txt": "ZQFAKE7731",
    "身分證正面.jpg": "ZQFAKE7731",
    "secrets/a.txt": "ZQFAKE7731",
    ".zsh_history": "ZQFAKE7731",
    ".npmrc": "ZQFAKE7731",
    ".pypirc": "ZQFAKE7731",
    ".dev.vars": "SHOOTER_PASS=ZQFAKE7731",
    ".envrc": "export DB_PASS=ZQFAKE7731",
    "prod.env.bak": "X=ZQFAKE7731",
    "env.txt": "DB_PASS=ZQFAKE7731",
    "release.jks": "ZQFAKE7731",
    "app.keystore": "ZQFAKE7731",
    "putty.ppk": "ZQFAKE7731",
    "AuthKey_ABC.p8": "ZQFAKE7731",
    "key.gpg": "ZQFAKE7731",
    "backup.asc": "ZQFAKE7731",
    "wallet.dat": "ZQFAKE7731",
    "rclone.conf": "[g]\ntype=drive\nx = ZQFAKE7731",
    "wp-config.php": "define('DB_PASSWORD','ZQFAKE7731');",
    "cookies.txt": ".a.com TRUE / FALSE 0 sid ZQFAKE7731",
    "logins.json": '{"encryptedPassword":"ZQFAKE7731"}',
    "bitwarden_export.json": '{"items":[{"login":{"username":"a","password":"ZQFAKE7731"}}]}',
    "1password.1pux": "ZQFAKE7731",
    "recovery-codes.txt": "ZQFAKE7731-1\nZQFAKE7731-2",
    "2FA備用碼.txt": "ZQFAKE7731",
    "token.pickle": "ZQFAKE7731",
    "帳戶.txt": "銀行 123 ZQFAKE7731",
    "pwd.txt": "ZQFAKE7731",
    "pw.txt": "gmail ZQFAKE7731",
    "pass.txt": "gmail ZQFAKE7731",
    "健保卡.jpg": "ZQFAKE7731",
    "居留證.jpg": "ZQFAKE7731",
    "駕照.png": "ZQFAKE7731",
    "存摺封面.jpg": "ZQFAKE7731",
    "戶口名簿.pdf": "ZQFAKE7731",
    "筆記.md": "gmail 密碼 ZQFAKE7731",
    "設定.md": "token: ZQFAKE7731",
    "會議.md": "一般會議記錄 NORMAL ZQFAKE7731",
    ".s3cfg": "secret_key = ZQFAKE7731",
    ".boto": "ZQFAKE7731",
    ".vault-token": "ZQFAKE7731",
    ".terraformrc": 'token="ZQFAKE7731"',
    "terraform.tfstate": '{"secret":"ZQFAKE7731"}',
    "docker-compose.yml": "POSTGRES_PASSWORD: ZQFAKE7731",
    "db.ini": "pass = ZQFAKE7731",
    "ftp.xml": '<Pass encoding="base64">ZQFAKE7731</Pass>',
}
NORMAL = "會議.md"  # 正常檔：內容要存得到，才能證明測試有效
# 檔名看不出來，只留檔名、不留內容
NAME_ONLY = {"db.ini", "docker-compose.yml", "ftp.xml", "筆記.md", "設定.md"}


@pytest.fixture
def scanned(fake_home):
    root = fake_home / "samples"
    for name, text in FILES.items():
        write(str(root / name), text)
    write_config([str(root)], store_summary=True)
    cfg = load_config()
    # 每一種副檔名都當成文字檔來讀，才不會因為沒讀內容而誤以為有擋住
    cfg.text_extensions = sorted({os.path.splitext(n)[1].lower() for n in FILES} - {""})
    cfg.text_filenames = sorted({os.path.basename(n) for n in FILES})
    conn = connect(cfg.db_path)
    scan_all(conn, cfg)
    yield cfg, conn
    conn.close()


def test_no_secret_content_or_name_is_stored(scanned):
    cfg, conn = scanned
    rows = {r[0]: r[1] for r in conn.execute("SELECT name, summary FROM files")}
    assert len(FILES) == 66
    assert MARK in rows[NORMAL]
    assert {n for n, s in rows.items() if s} == {NORMAL}
    assert set(rows) == NAME_ONLY | {NORMAL}


def test_old_index_is_cleaned_after_rules_change(scanned, monkeypatch):
    """舊規則收進來的檔名和內容，更新後再掃描一次就要清掉。"""
    cfg, conn = scanned
    with monkeypatch.context() as m:
        m.setattr("aifindex.scanner.RULES_VERSION", 1)
        m.setattr("aifindex.scanner.looks_sensitive", lambda text: False)
        m.setattr(PathFilter, "skip_file", lambda self, name: False)
        scan_all(conn, cfg)
    before = conn.execute("SELECT count(*) FROM files WHERE summary LIKE ?", (f"%{MARK}%",)).fetchone()[0]
    assert before > 30
    scan_all(conn, cfg)
    rows = {r[0]: r[1] for r in conn.execute("SELECT name, summary FROM files")}
    assert set(rows) == NAME_ONLY | {NORMAL} and {n for n, s in rows.items() if s} == {NORMAL}


@pytest.mark.parametrize("text", ("DB_PASS=x", "pass = x", '"pass": "x"', "SMTP_PASS: x", "<Pass encoding=1>x</Pass>",
                                  "# Netscape HTTP Cookie File", "# HTTP Cookie File"))
def test_pass_style_is_blocked(text):
    assert looks_sensitive("前面的文字\n" + text)


@pytest.mark.parametrize("text", ("bypass = true", "compass: north", "pass the test", "passenger: 3", "if x:\n    pass\n"))
def test_ordinary_text_is_not_blocked(text):
    assert not looks_sensitive(text)


@pytest.mark.parametrize("name", ("report.docx", "passenger_list.csv", "compass.txt", "bypass.js", "environment.md",
                                  "cookie食譜.md", "帳戶明細.xlsx", "barcode.png"))
def test_ordinary_names_are_not_blocked(env, name):
    assert not PathFilter(env["cfg"]).skip_file(name)


# ---------- 只在文件檔擋的檔名 ----------

VALUE = "zq8fake7731token"  # 只有一串亂碼：內容檢查看不出來，一定要靠檔名擋
DOC_EXTS = (".txt", ".json", ".csv", ".tsv", ".yaml", ".yml", ".md", ".ini", ".cfg", ".conf", ".toml", ".xml", ".log",
            ".rtf", "")
SECRET_DOCS = ("token.csv", "tokens.yaml", "github_token.md", "access_token", ".token", "github.token", "Deploy.TOKENS",
               "ＴＯＫＥＮ.csv", "Token.MD",
               "key.csv", "deploy_key.yaml", "pass.md", "pw", "pwd.ini", "cookies.json", "oauth_client.yaml", "auth.toml")
ALLOWED = ("design-tokens.json", "design_token.md", "design-token.yaml", "tokenizer.json", "tokenizer_config.json",
           "token.py", "auth.ts", "oauth.js", "keyboard.md", "author.md", "monkey.txt")


@pytest.mark.parametrize("ext", DOC_EXTS)
@pytest.mark.parametrize("stem", ("token", "my-tokens", "key", "api2_key", "pass", "pw", "pwd", "cookies", "oauth2", "auth"))
def test_secret_word_is_blocked_in_every_document_type(env, stem, ext):
    assert PathFilter(env["cfg"]).skip_file(stem + ext)
    assert PathFilter(env["cfg"]).skip_file((stem + ext).upper())


@pytest.mark.parametrize("name", ("design-tokens-secret.json", "design-tokens.token", "tokenizer.tokens", "tokenizer_password.txt", "designtoken.json"))
def test_exceptions_do_not_open_other_rules(env, name):
    assert PathFilter(env["cfg"]).skip_file(name)


@pytest.mark.parametrize("how", ("scan", "watch", "rename", "manual", "ai"))
def test_secret_documents_stay_out_by_every_route(env, how):
    """掃描、監聽、改名、手動加入、AI 工具加入，檔名和內容都不能進資料庫；例外的和程式碼檔照常收錄。"""
    cfg, conn, folder = env["cfg"], env["conn"], env["root"] + "/projA"
    blocked = [f"{folder}/{n}" for n in SECRET_DOCS]
    allowed = [f"{folder}/{n}" for n in ALLOWED]
    if how == "rename":
        for i, p in enumerate(blocked + allowed):
            write(f"{folder}/old{i}.md", "一般筆記")
        scan_all(conn, cfg)
        w = Watcher(cfg)
        for i, p in enumerate(blocked + allowed):
            write(f"{folder}/old{i}.md", VALUE if p in blocked else "一般筆記")
            os.replace(f"{folder}/old{i}.md", p)
            w.apply([("deleted", f"{folder}/old{i}.md", False), ("changed", p, False)])
    else:
        for p in blocked:
            write(p, VALUE)
        for p in allowed:
            write(p, "一般筆記")
        if how == "scan":
            scan_all(conn, cfg)
        elif how == "watch":
            Watcher(cfg).apply([("changed", p, False) for p in blocked + allowed])
        for p in blocked + allowed:
            if how == "manual":
                assert refresh_path(conn, cfg, p) == "skipped" or p in allowed
                assert api.add_path(conn, cfg, p)["action"] == "skipped" or p in allowed
            elif how == "ai":
                r = call_tool("add_to_index", {"path": p}, cfg, allow_write=True)
                assert r["action"] == "skipped" or p in allowed
    names = {os.path.basename(r[0]) for r in conn.execute("SELECT path FROM files")}
    assert not names & {os.path.basename(p) for p in blocked}
    assert {os.path.basename(p) for p in allowed} <= names
    for f in os.listdir(cfg.db_dir):
        with open(os.path.join(cfg.db_dir, f), "rb") as fh:
            data = fh.read()
        assert VALUE.encode() not in data and b"github_token" not in data and b"access_token" not in data, f
        assert b"github.token" not in data and b"Deploy.TOKENS" not in data, f

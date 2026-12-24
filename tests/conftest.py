import os

import pytest

from aifindex.config import load_config, write_config
from aifindex.db import connect


def write(path, text="", encoding="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=encoding) as f:
        f.write(text)


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    """家目錄和資料夾位置全部換成暫存資料夾，測試不會碰到真的檔案。"""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(k, str(home))
    for k in ("XDG_DATA_HOME", "AIFINDEX_HOME", "AIFINDEX_CONFIG"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    return home


@pytest.fixture
def env(fake_home, monkeypatch):
    """選好一個資料夾，並開啟「存文字檔開頭」的環境。"""
    data = fake_home / "data"
    root = fake_home / "root"
    monkeypatch.setenv("AIFINDEX_HOME", str(data))
    write(str(root / "projA" / "README.md"), "# 專案A\n這是合約管理系統的說明文件，包含採購流程。\n")
    write(str(root / "projA" / "src" / "main.py"), "def hello():\n    return 'world'\n")
    write(str(root / "projA" / ".env"), "API_KEY=secret")
    write(str(root / "projB" / "node_modules" / "x" / "index.js"), "junk")
    write(str(root / "projB" / "docs" / "notes.txt"), "會議紀錄 2026 年度預算規劃", encoding="cp950")
    with open(root / "projB" / "blob.bin", "wb") as f:
        f.write(b"\x00\x01binary" * 100)
    cfg_path = write_config([str(root)], store_summary=True)
    cfg = load_config(cfg_path)
    conn = connect(cfg.db_path)
    yield {"cfg": cfg, "conn": conn, "root": cfg.roots[0], "cfg_path": str(cfg_path)}
    conn.close()

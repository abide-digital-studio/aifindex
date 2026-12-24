"""設定檔讀取與預設路徑。"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .identity import APP_NAME, env
from .paths import norm_path, real_path, under
from .sensitive import fold, is_hidden


def data_dir() -> Path:
    """本機資料夾：放資料庫、設定檔、INDEX.md。刻意避開雲端同步資料夾。"""
    override = env("HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def default_config_path() -> Path:
    return Path(env("CONFIG") or (data_dir() / "config.toml")).expanduser()


def example_config_text() -> str:
    return resources.files(__package__).joinpath("config.example.toml").read_text(encoding="utf-8")


def make_private_dir(path: str | os.PathLike) -> None:
    """建立只有自己能進去的資料夾。已經存在、又不是本程式專用的資料夾，不改它的權限。"""
    p = Path(path)
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
        os.chmod(p, 0o700)
    elif norm_path(p) == norm_path(data_dir()):
        os.chmod(p, 0o700)


def write_private(path: str | os.PathLike, text: str) -> None:
    """寫出只有自己能讀寫的檔案（先寫暫存檔再換上去）。"""
    make_private_dir(os.path.dirname(path) or ".")
    tmp = f"{path}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def blocked_part(path: str) -> str | None:
    """路徑裡不能當成索引範圍的資料夾：. 開頭的，和家目錄裡的系統資料夾，都常放登入資料。

    沒有就回傳 None。家目錄本身的位置不算；iCloud 和雲端硬碟在 Library 底下，可以選。
    """
    home = real_path("~")
    if under(home, path):
        return None
    in_home = under(path, home)
    parts = [p for p in (path[len(home):] if in_home else path).split("/") if p]
    if in_home and fold(parts[0]) in ("library", "appdata", "application data"):
        if parts[1:2] not in (["CloudStorage"], ["Mobile Documents"]):
            return parts[0]
    return next((p for p in parts if is_hidden(p)), None)


@dataclass
class Config:
    roots: list[str] = field(default_factory=list)  # 沒有預設範圍，一定要使用者自己選
    store_summary: bool = False  # 預設只存檔名，不存內容
    db_path: str = ""
    export_path: str = ""
    summary_chars: int = 400
    max_summary_bytes: int = 1_048_576
    reconcile_hours: float = 24
    exclude_dirs: list[str] = field(default_factory=list)  # 加在內建清單之外
    exclude_files: list[str] = field(default_factory=list)  # 加在內建清單之外
    text_extensions: list[str] = field(default_factory=list)
    text_filenames: list[str] = field(default_factory=list)
    source: str = ""
    rejected_roots: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._check_types()
        real = [real_path(r) for r in self.roots]
        self.roots = [r for r in real if not blocked_part(r)]
        self.rejected_roots = [r for r in real if blocked_part(r)]
        self.db_path = norm_path(self.db_path) if self.db_path else norm_path(data_dir() / "index.db")
        self.export_path = (
            norm_path(self.export_path) if self.export_path else norm_path(data_dir() / "INDEX.md")
        )
        self.text_extensions = [e.lower() if e.startswith(".") else "." + e.lower() for e in self.text_extensions]

    def _check_types(self) -> None:
        """設定寫錯就停下來說明，不要默默用錯的值。例如 store_summary = "false" 會被當成開啟。"""
        if not isinstance(self.store_summary, bool):
            raise ValueError("設定檔的 store_summary 只能寫 true 或 false，不要加引號")
        for name in ("roots", "exclude_dirs", "exclude_files", "text_extensions", "text_filenames"):
            v = getattr(self, name)
            if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                raise ValueError(f'設定檔的 {name} 要寫成清單，例如 {name} = ["文字"]')
        for name in ("summary_chars", "max_summary_bytes", "reconcile_hours"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise ValueError(f"設定檔的 {name} 要寫 0 以上的數字")

    @property
    def db_dir(self) -> str:
        return os.path.dirname(self.db_path)

    @property
    def lock_path(self) -> str:
        return os.path.join(self.db_dir, "watch.lock")


def _from_dict(d: dict, source: str = "") -> Config:
    known = {k: v for k, v in d.items() if k in Config.__dataclass_fields__ and k not in ("source", "rejected_roots")}
    return Config(**known, source=source)


def default_config() -> Config:
    return _from_dict(tomllib.loads(example_config_text()), source="(內建預設)")


def load_config(path: str | os.PathLike | None = None) -> Config:
    p = Path(path).expanduser() if path else default_config_path()
    if not p.exists():
        return default_config()
    with open(p, "rb") as f:
        return _from_dict(tomllib.load(f), source=str(p))


def write_config(roots: list[str], store_summary: bool = False, path: str | os.PathLike | None = None) -> Path:
    """產生設定檔（已存在就不覆寫）。回傳設定檔路徑。"""
    p = Path(path).expanduser() if path else default_config_path()
    if p.exists():
        return p
    # JSON 字串也是合法的 TOML 字串，路徑有引號或反斜線也不會壞掉
    roots_toml = ", ".join(json.dumps(real_path(r), ensure_ascii=False) for r in roots)
    text = example_config_text().replace("roots = []", f"roots = [{roots_toml}]", 1)
    if store_summary:
        text = text.replace("store_summary = false", "store_summary = true", 1)
    write_private(p, text)
    return p

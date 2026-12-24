"""和同一台電腦上的其他工具分開：不共用、也不覆蓋別人的設定、資料庫和開機自動啟動。

假家目錄裡先放一個「鄰居工具」，名稱的格式和本專案一樣，只有工具名稱不同。
launchctl、systemctl、crontab 都是假的，只留下紀錄；每次執行腳本前都會先確認沒有用到真的。
"""

import json
import os
import plistlib
import re
import shutil
import sqlite3
import stat
import subprocess
import sys

import pytest

from aifindex import cli, identity
from aifindex.config import data_dir, default_config_path, load_config
from aifindex.mcp_server import build_server

from conftest import write

NAME = "aifindex"
VENDOR = "com.abide-digital-studio"
NEIGHBOR = "neighbor-tool"
REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPTS = [f"scripts/{system}/{action}-autostart.sh" for system in ("macos", "linux")
           for action in ("install", "uninstall")]
FAKED = ("launchctl", "systemctl", "crontab", "nohup", "ps", "plutil", "uname")
REAL_TOOLS = ("bash", "sh", "cat", "chmod", "dirname", "grep", "id", "mkdir", "mv", "rm", "sed", "tr")

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="shell 腳本")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---------- 1. 名稱 ----------

def test_default_files_are_in_own_folder(fake_home):
    cfg = load_config()
    assert data_dir().name == NAME
    assert default_config_path() == data_dir() / "config.toml"
    for p, name in ((cfg.db_path, "index.db"), (cfg.export_path, "INDEX.md"), (cfg.lock_path, "watch.lock")):
        assert os.path.basename(p) == name and os.path.basename(os.path.dirname(p)) == NAME
        assert os.path.realpath(p).startswith(os.path.realpath(fake_home))


def test_environment_variables_have_own_prefix(fake_home, monkeypatch):
    assert identity.ENV_PREFIX == "AIFINDEX"
    monkeypatch.setenv("NEIGHBOR_TOOL_HOME", str(fake_home / "n"))
    monkeypatch.setenv("NEIGHBOR_TOOL_CONFIG", str(fake_home / "n.toml"))
    assert data_dir().name == NAME and default_config_path().parent.name == NAME
    monkeypatch.setenv("AIFINDEX_HOME", str(fake_home / "mine"))
    assert data_dir() == fake_home / "mine"
    monkeypatch.setenv("AIFINDEX_CONFIG", str(fake_home / "mine.toml"))
    assert default_config_path() == fake_home / "mine.toml"

    # 程式直接讀取的環境變數，除了系統本來就有的，都要用自己的開頭
    used = set()
    for folder in ("src/aifindex", "examples"):
        for f in os.listdir(os.path.join(REPO, folder)):
            if f.endswith(".py"):
                used |= set(re.findall(r"environ(?:\.get\(|\[)\s*[\"']([^\"']+)", read(os.path.join(REPO, folder, f))))
    assert {n for n in used if not n.startswith("AIFINDEX_")} <= {"LOCALAPPDATA", "XDG_DATA_HOME"}


def test_mcp_name(fake_home, capsys):
    assert build_server().name == NAME

    def config(client):
        assert cli.main(["mcp-config", "--client", client]) == 0
        return capsys.readouterr().out

    assert f"claude mcp add {NAME} " in config("claude-code")
    codex = config("codex")
    assert f"codex mcp add {NAME} " in codex and f"[mcp_servers.{NAME}]" in codex
    for client in ("claude-desktop", "gemini", "json"):
        assert list(json.loads(config(client).split("\n", 1)[1])["mcpServers"]) == [NAME]


def test_autostart_names_come_from_app_sh():
    names = dict(re.findall(r'^(APP\w*)="([^"]*)"$', read(os.path.join(REPO, "scripts/app.sh")), re.M))
    assert names == {"APP": NAME, "APP_VENDOR": VENDOR}
    for s in SCRIPTS:
        text = read(os.path.join(REPO, s))
        assert '. "$REPO/scripts/app.sh"' in text, s
        assert NAME not in text and VENDOR not in text, f"{s} 不能把名稱寫死"
        for var in ("APP", "APP_VENDOR"):
            assert not re.search(rf"^\s*{var}=", text, re.M), f"{s} 不能自己改名稱"
    for s in SCRIPTS[:2]:
        assert 'LABEL="$APP_VENDOR.$APP"' in read(os.path.join(REPO, s))


# ---------- 2. 和鄰居放在同一台電腦 ----------

def snapshot(top):
    """每個檔案的內容、修改時間和權限；資料夾只記有沒有。"""
    out = {}
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            rel = os.path.relpath(p, top)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("link", os.readlink(p), st.st_mtime_ns)
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("dir",)
            else:
                with open(p, "rb") as f:
                    out[rel] = (f.read(), st.st_mtime_ns, stat.S_IMODE(st.st_mode))
    return out


def changes(before, after):
    return ([f"少了 {p}" for p in sorted(before.keys() - after.keys())]
            + [f"被改 {p}" for p in sorted(before.keys() & after.keys()) if before[p] != after[p]])


class Machine:
    """一台假電腦：假家目錄、假的系統指令、已經裝好的鄰居工具，和一份本專案。"""

    def __init__(self, tmp_path, home, system="Darwin", missing=()):
        self.home, self.bin = str(home), str(tmp_path / "bin")
        self.log, self.cron = str(tmp_path / "commands.log"), str(tmp_path / "crontab")
        self.app = os.path.join(self.home, "Tools", "app")
        self.missing = missing
        self.env = {"HOME": self.home, "PATH": self.bin, "LANG": "C.UTF-8", "USER": "tester",
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
                    "PYTHONPATH": os.path.join(self.app, "src")}
        self._commands(system)
        self._project()
        self._neighbor()
        self.guard()
        self.before = snapshot(self.home)

    def _commands(self, system):
        os.makedirs(self.bin)
        for t in REAL_TOOLS:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        body = {
            "uname": f"echo {system}\n",
            # 真的 crontab 會讀完才寫入，所以先寫到暫存檔
            "crontab": f'if [ "$1" = "-l" ]; then cat "{self.cron}"; '
                       f'else cat > "{self.cron}.tmp"; mv "{self.cron}.tmp" "{self.cron}"; fi\n',
        }
        for c in FAKED:
            if c not in self.missing:
                self._script(os.path.join(self.bin, c),
                             f'echo "{c} $*" >> "{self.log}"\n' + body.get(c, "exit 0\n"))
        write(self.log)

    @staticmethod
    def _script(path, body):
        write(path, "#!/bin/sh\n# fake\n" + body)
        os.chmod(path, 0o755)

    def _project(self):
        for d in ("src", "scripts"):
            shutil.copytree(os.path.join(REPO, d), os.path.join(self.app, d), symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        self._script(os.path.join(self.app, ".venv", "bin", "python"), f'exec "{sys.executable}" "$@"\n')
        # 已經裝好，不該再跑 start.sh；真的跑了就留下紀錄並失敗，不會去下載套件
        self._script(os.path.join(self.app, "start.sh"), f'echo "start.sh $*" >> "{self.log}"\nexit 9\n')

    def _neighbor(self):
        work = os.path.join(self.home, "Work")
        write(os.path.join(work, "採購合約.md"), "付款條件")
        for base in ("Library/Application Support", ".local/share", "AppData/Local"):
            d = os.path.join(self.home, base, NEIGHBOR)
            write(d + "/config.toml", f"roots = [{json.dumps(work)}]\n")
            write(d + "/INDEX.md", "# 鄰居的概要\n")
            write(d + "/watch.lock", "99999999")
            conn = sqlite3.connect(d + "/index.db")
            conn.execute("CREATE TABLE neighbor(note TEXT)")
            conn.execute("INSERT INTO neighbor VALUES('鄰居的資料')")
            conn.commit()
            conn.close()
        write(f"{self.home}/Library/LaunchAgents/{VENDOR}.{NEIGHBOR}.plist", "<plist>neighbor</plist>\n")
        units = f"{self.home}/.config/systemd/user"
        write(f"{units}/{NEIGHBOR}.service", "[Service]\nExecStart=/opt/neighbor\n")
        os.makedirs(f"{units}/default.target.wants")
        os.symlink(f"../{NEIGHBOR}.service", f"{units}/default.target.wants/{NEIGHBOR}.service")
        write(f"{self.home}/.config/autostart/{NEIGHBOR}.desktop", "[Desktop Entry]\nExec=/opt/neighbor\n")
        self.cron_before = f"@reboot /opt/neighbor watch # {NEIGHBOR}-autostart\n"
        write(self.cron, self.cron_before)
        for d, _, files in os.walk(self.home):  # 舊的修改時間，有人重寫就看得出來
            for f in files:
                if NEIGHBOR in os.path.join(d, f):
                    os.utime(os.path.join(d, f), (1_700_000_000, 1_700_000_000), follow_symlinks=False)

    def guard(self):
        """執行任何東西之前先確認：HOME 是假的，系統指令只找得到假的。不符合就失敗。"""
        import pwd

        real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
        assert self.env["HOME"] == self.home and os.path.realpath(self.home) != real_home
        assert os.path.realpath(self.home).startswith(os.path.realpath(os.path.dirname(self.bin)))
        assert self.env["PATH"] == self.bin
        assert not {"BASH_ENV", "ENV", "XDG_CONFIG_HOME", "XDG_DATA_HOME"} & self.env.keys()
        for c in FAKED:
            found = subprocess.run([self.bin + "/bash", "-c", 'command -v "$1"', "_", c], env=self.env,
                                   capture_output=True, text=True).stdout.strip()
            if c in self.missing:
                assert found == "", f"不該找得到 {c}"
            else:
                assert found == f"{self.bin}/{c}" and not os.path.islink(found) and "# fake" in read(found), c
        for s in SCRIPTS + ["scripts/app.sh"]:
            text = read(os.path.join(self.app, s))
            assert not re.search(r"/(launchctl|systemctl|crontab|loginctl)\b", text), f"{s} 用了完整路徑"
            assert not re.search(r"^\s*(export\s+)?PATH=", text, re.M), f"{s} 改了 PATH"

    def run(self, *args):
        self.guard()
        return subprocess.run(args, env=self.env, cwd=self.home, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def tool(self, *args):
        return self.run(self.app + "/.venv/bin/python", "-m", NAME, *args)

    def script(self, name):
        return self.run(self.bin + "/bash", os.path.join(self.app, name))

    def check_neighbor(self, step):
        problems = changes(self.before, snapshot(self.home))
        if NEIGHBOR in read(self.log):
            problems.append("系統指令碰到鄰居：" + next(x for x in read(self.log).splitlines() if NEIGHBOR in x))
        if self.cron_before not in read(self.cron):
            problems.append("鄰居的 crontab 不見了")
        assert not problems, f"「{step}」影響到鄰居：{problems}"

    def new_files(self):
        now = snapshot(self.home)
        return {p for p in now.keys() - self.before.keys() if now[p][0] != "dir"}


def run_steps(m, *steps):
    """依序執行，每一步都先看鄰居有沒有受影響，全部做完才看有沒有成功。

    這樣名稱真的撞在一起時，會走到覆蓋那一步，錯誤訊息直接列出被改的檔案，
    不會因為前面某一步先停下來，就看不出測試有沒有用。
    """
    failed, results = [], []
    for name, action in steps:
        r = action()
        m.check_neighbor(name)
        results.append(r)
        if r.returncode:
            failed.append(f"{name}：{r.stdout}{r.stderr}")
    assert not failed, failed
    return results


def own_data_dir(m):
    base = "Library/Application Support" if sys.platform == "darwin" else ".local/share"
    return f"{base}/{NAME}"


@posix_only
def test_setup_scan_rebuild_leave_neighbor_alone(tmp_path, fake_home):
    m = Machine(tmp_path, fake_home)
    results = run_steps(
        m,
        ("設定", lambda: m.tool("init", "--root", m.home + "/Work")),
        ("掃描", lambda: m.tool("scan")),
        ("搜尋", lambda: m.tool("search", "合約", "--json")),
        ("重建", lambda: m.tool("rebuild", "--yes")),
        ("清空", lambda: m.tool("rebuild", "--yes", "--no-scan")),
    )
    assert json.loads(results[2].stdout)["count"] == 1
    # 新的檔案全部在自己的資料夾
    assert {os.path.dirname(p) for p in m.new_files()} == {own_data_dir(m)}


@posix_only
@pytest.mark.parametrize("system, missing, created", (
    ("Darwin", (), f"Library/LaunchAgents/{VENDOR}.{NAME}.plist"),
    ("Linux", (), f".config/systemd/user/{NAME}.service"),
    ("Linux", ("systemctl",), None),  # 改用 crontab
    ("Linux", ("systemctl", "crontab"), f".config/autostart/{NAME}.desktop"),
), ids=("launchd", "systemd", "crontab", "desktop"))
def test_autostart_leaves_neighbor_alone(tmp_path, fake_home, system, missing, created):
    m = Machine(tmp_path, fake_home, system, missing)
    folder = "macos" if system == "Darwin" else "linux"
    before_install = set()

    def install():
        before_install.update(m.new_files())
        return m.script(f"scripts/{folder}/install-autostart.sh")

    run_steps(m, ("設定", lambda: m.tool("init", "--root", m.home + "/Work")), ("安裝自動啟動", install))
    added = {p for p in m.new_files() - before_install if not p.startswith(own_data_dir(m) + "/")}
    log = read(m.log)
    assert "start.sh" not in log
    if created:
        assert added == {created}
        assert read(m.cron) == m.cron_before
    else:
        assert added == set()
        assert read(m.cron).splitlines()[1].endswith(f"-m {NAME} watch >> \"{m.home}/{own_data_dir(m)}/{NAME}.log\""
                                                     f" 2>&1 # {NAME}-autostart")
    if system == "Darwin":
        with open(os.path.join(m.home, created), "rb") as f:
            plist = plistlib.load(f)
        assert plist["Label"] == f"{VENDOR}.{NAME}" and plist["ProgramArguments"][1:] == ["-m", NAME, "watch"]
        assert f"launchctl bootstrap gui/{os.getuid()} {m.home}/{created}" in log
    elif not missing:
        assert f"systemctl --user enable --now {NAME}.service" in log

    run_steps(m, ("移除自動啟動", lambda: m.script(f"scripts/{folder}/uninstall-autostart.sh")))
    assert {p for p in m.new_files() - before_install if not p.startswith(own_data_dir(m) + "/")} == set()
    assert read(m.cron) == m.cron_before

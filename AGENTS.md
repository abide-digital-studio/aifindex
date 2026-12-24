# AGENTS.md

> Claude Code 透過 `CLAUDE.md`、Gemini CLI 透過 `GEMINI.md`、Codex 直接讀取本檔，內容相同。

## 這個 repo 是什麼

`aifindex`：讓 AI 找得到使用者電腦裡的檔案。SQLite + FTS5 本機索引、watchdog 監聽，
提供 MCP server、命令列，以及 OpenAI、Anthropic、Gemini function calling 格式的工具定義。

使用索引（不是改程式）時，請看 [docs/AI_GUIDE.md](docs/AI_GUIDE.md)。

## 開發和測試

```bash
python3 -m venv .venv && . .venv/bin/activate   # Windows：.venv\Scripts\activate
pip install -c constraints.txt -e ".[dev]"
pytest -q
```

測試只用自己產生的假資料，家目錄也換成暫存資料夾，不會讀到你的檔案。

## 隱私和權限的規則（一定要守住）

這些規則都有測試，在 `tests/test_privacy.py`。改程式時不能放寬：

1. **沒有預設的掃描範圍。** 第一次一定要使用者自己選，直接按 Enter 就結束。
2. **預設不存內容**，只存檔名、路徑、大小和修改時間。
3. **內建排除清單一定有效。** 設定檔只能再加，不能拿掉。
4. **存內容之前先檢查**，像密碼或金鑰就只存檔名。
5. **給 AI 的工具預設只能讀取**，`--allow-write` 才能修改索引。
6. **只能加入使用者選的資料夾裡的檔案**，用真實路徑比對。不跟著捷徑走。
7. **移除就要真的清掉**，資料庫檔和 `-wal` 檔裡都不能留下舊內容。
8. **資料夾權限 700、檔案 600。**

不要把真實的檔名、路徑或個人資料寫進程式、測試和 Issue。

## 程式結構

| 檔案 | 職責 |
|---|---|
| `src/aifindex/identity.py` | 專案名稱、環境變數名稱、給使用者看的完整指令 |
| `src/aifindex/config.py` | 設定檔、預設資料夾、檔案權限 |
| `src/aifindex/setup_wizard.py` | 第一次執行的問題 |
| `src/aifindex/sensitive.py` | 內建排除清單、機密內容檢查。改了規則要把 `RULES_VERSION` 加 1 |
| `src/aifindex/paths.py` | 路徑正規化、真實路徑、範圍比對 |
| `src/aifindex/db.py` | 資料表、FTS5、唯讀連線、清除舊內容 |
| `src/aifindex/scanner.py` | 掃描、讀文字檔開頭、單一路徑更新 |
| `src/aifindex/api.py` | 查詢和修改索引（回傳 dict） |
| `src/aifindex/tools.py` | **唯一的工具定義來源**：輸出各家格式、`call_tool()` 執行 |
| `src/aifindex/mcp_server.py` | MCP 工具（交給 `tools.call_tool` 執行；相容 mcp 1.x 和 2.x） |
| `src/aifindex/watcher.py` | 監聽、防止重複執行、定期完整檢查 |
| `src/aifindex/exporter.py` | 產生 `INDEX.md` |
| `src/aifindex/cli.py` | 命令列 |
| `examples/` | OpenAI、Anthropic、Gemini 的範例 |
| `scripts/` | 開機自動啟動（macOS、Linux） |

## 其他規則

- 新增或修改工具：先改 `tools.py` 的 `TOOLS`，再改 `mcp_server.py` 的函式參數，並更新 `docs/AI_GUIDE.md` 和 `docs/COMMANDS.md`。`test_mcp_tools_match_registry` 會檢查前兩者一致。
- 重新掃描不可以覆蓋標籤和備註（見 `scanner.UPSERT_SQL`）。
- 查詢一律用唯讀連線；寫入要短。
- 給使用者看的指令要印完整路徑，用 `identity.command_hint()`。
- 新功能要有測試，`pytest -q` 全過才能提交。

## 專案名稱

名稱集中在下面幾個地方。資料夾位置、環境變數、MCP 名稱、自動啟動的名稱都是從這裡算出來的：

1. `src/aifindex/` 資料夾的名稱（`identity.APP_NAME` 直接用它）
2. `pyproject.toml`
3. `scripts/app.sh`，和 `start.bat` 開頭的 `APP`
4. 說明文件、`examples/` 和 `tests/` 裡的文字與 import

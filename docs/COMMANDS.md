# 全部指令

[回到首頁](../README.md) ｜ [給 AI 看的操作說明](AI_GUIDE.md) ｜ [各系統注意事項和限制](PLATFORMS.md)

下面的 `aifindex` 都要換成完整位置，並先進到 aifindex 資料夾：

- macOS、Linux：`.venv/bin/aifindex`
- Windows：`.venv\Scripts\aifindex`

## 指令一覽

### 設定和掃描

| 指令 | 說明 |
|---|---|
| `aifindex start` | 第一次先問你要索引哪個資料夾，接著掃描、持續監聽。start 腳本執行的就是它 |
| `aifindex start --once` | 只掃描一次，不監聽 |
| `aifindex init` | 只選資料夾、產生設定檔，不掃描 |
| `aifindex config` | 顯示設定檔、資料庫位置，和索引了哪些資料夾 |
| `aifindex scan` | 掃描一次，只更新有變動的檔案 |
| `aifindex watch` | 掃描後持續監聽。加上 `--no-scan` 就不先掃描 |
| `aifindex rebuild` | 清空整份索引，再重新掃描。**標籤和備註也會清掉**。只想清空，加上 `--no-scan` |
| `aifindex optimize` | 整理搜尋索引，大量更新後使用 |
| `aifindex export` | 重新產生 `INDEX.md` 概要 |

不想回答問題時（例如寫成腳本），`start` 和 `init` 可以加上：

| 參數 | 說明 |
|---|---|
| `--root 資料夾` | 直接指定資料夾，可以重複寫好幾個 |
| `--store-text` | 存文字檔開頭約 400 字。接上的 AI 看得到這些文字 |
| `--allow-broad` | 允許整個家目錄或整顆磁碟。不建議 |

### 查詢

| 指令 | 說明 |
|---|---|
| `aifindex search 關鍵字` | 搜尋。可以加 `--ext py,md`、`--project 名稱`、`--path 資料夾`、`--days 7`、`--tag 標籤`、`--limit 20`、`--json` |
| `aifindex recent --days 7` | 最近改過的檔案 |
| `aifindex get 檔案路徑` | 一個檔案的索引資料 |
| `aifindex projects` | 列出專案，也就是你選的資料夾裡第一層的資料夾 |
| `aifindex stats` | 統計 |
| `aifindex sql "SELECT …"` | 唯讀 SQL 查詢，最多跑 3 秒 |

### 修改索引

這些指令只改索引，不會動到你的檔案。

| 指令 | 說明 |
|---|---|
| `aifindex add 路徑` | 重新索引檔案或資料夾，只限你選的資料夾裡面 |
| `aifindex tag 路徑 --add a,b --remove c --note "…"` | 改標籤和備註。`--set` 整組取代標籤，`--append-note` 加一行備註 |
| `aifindex remove 路徑` | 從索引移除。檔案還在你選的資料夾裡時，下次掃描會再加回來 |

## 設定檔

位置用 `aifindex config` 查。改完重新執行 start 腳本就生效。

| 設定 | 預設 | 說明 |
|---|---|---|
| `roots` | 沒有 | 要索引的資料夾，可以放好幾個 |
| `store_summary` | `false` | 要不要存文字檔開頭。改回 `false`，下次掃描會清掉已存的文字 |
| `summary_chars` | `400` | 最多存幾個字 |
| `exclude_dirs`、`exclude_files` | 空的 | 另外要排除的資料夾和檔案，會**加在**內建清單上 |
| `reconcile_hours` | `24` | 監聽時，每隔幾小時完整檢查一次 |
| `db_path`、`export_path` | 空的 | 資料庫和 `INDEX.md` 的位置。留空就放在預設資料夾 |

其他設定見設定檔裡的說明。

## 內建排除清單

這份清單寫在程式裡（`src/aifindex/sensitive.py`），一定有效。符合的檔案連檔名都不會進索引。

| 類別 | 內容 |
|---|---|
| 資料夾 | 所有 `.` 開頭的，還有 `node_modules`、`venv`、`env`、`dist`、`build`、`out`、`target`、`vendor`、`Library`、`AppData`、`secrets` 等 |
| 環境設定 | `.env`、`.env.*`、`*.env`、`*.env.*`、`.envrc`、`.dev.vars*`、`*.tfvars`、`*.tfstate*` 等 |
| 金鑰、憑證 | `*.pem`、`*.key`、`*.p12`、`*.kdbx`、`*.jks`、`*.p8`、`*.gpg`、`id_rsa*`、`*apikey*`、`*secret*`、`*金鑰*` 等 |
| 密碼 | `*密碼*`、`*帳密*`、`*帳號*`、`*password*`、`*passwd*`、`*credential*`、`*備用碼*`、`*復原碼*`、`*recovery*code*`、`*backup*code*` 等 |
| 登入檔 | `.netrc`、`.git-credentials`、`.npmrc`、`*.token`、`*.tokens`、`rclone.conf`、`wp-config.php` 等 |
| 檔名有這些字的文件 | `*token*`、`key`、`*_key`、`pass`、`pw`、`pwd`、`auth`、`oauth*`、`*cookies*`。只擋文件檔（`.txt`、`.json`、`.csv`、`.tsv`、`.yaml`、`.yml`、`.md`、`.ini`、`.cfg`、`.conf`、`.toml`、`.xml`、`.log`、`.rtf`）和沒有副檔名的檔案。`token.py` 這類程式碼檔照常收錄，`design-tokens`、`design_tokens`、`tokenizer` 開頭的也照常收錄 |
| 證件 | `*身分證*`、`*護照*`、`*健保卡*`、`*居留證*`、`*駕照*`、`*存摺*`、`*戶口名簿*` |
| 其他 | 暫存檔、aifindex 自己的資料夾 |

- **清單擋不住全部機密檔案。** 檔名看不出來的，還是會進索引。
- Keynote 簡報的副檔名也是 `.key`，所以搜不到。`next.env.d.ts`、`.env.example` 這類檔名也會被一起擋掉。
- 開啟「存文字檔開頭」時，內容提到密碼、像金鑰或身分證字號的檔案，只存檔名，不存內容。
- 捷徑（符號連結）不會進索引。

## 讓 AI 使用索引

### 方法一：MCP

```bash
aifindex mcp-config                  # 印出所有工具的設定
aifindex mcp-config --client codex   # 只印一個：claude-code、codex；claude-desktop、gemini、json 沒有實測
aifindex mcp-config --allow-write    # 開放修改索引
```

| 工具 | 預設就有 | 用途 |
|---|---|---|
| `search_files` | ✅ | 搜尋檔名、路徑、標籤、備註，可以用副檔名、專案、資料夾、天數、標籤篩選 |
| `recent_changes` | ✅ | 最近幾天改過的檔案 |
| `get_file` | ✅ | 一個檔案的索引資料 |
| `list_projects` | ✅ | 專案清單 |
| `index_stats` | ✅ | 索引統計 |
| `run_sql` | ✅ | 唯讀 SQL 查詢 |
| `add_to_index` | 要加 `--allow-write` | 重新索引檔案或資料夾，只限你選的資料夾裡面 |
| `update_file_info` | 要加 `--allow-write` | 改標籤和備註 |
| `remove_from_index` | 要加 `--allow-write` | 從索引移除，不會刪除實際檔案 |

### 方法二：`aifindex call`

給能執行終端機指令的 AI。工具和參數與 MCP 相同，輸出 JSON，出錯時以代碼 1 結束。

```bash
aifindex call search_files query="合約 採購" ext=md
aifindex call recent_changes '{"days": 3}'
aifindex call update_file_info path=/Users/me/Work/README.md add_tags=文件,規格 --allow-write
```

`key=value` 的寫法各種終端機都能用，多個值用逗號分隔。

### 方法三：function calling（自己寫程式）

```bash
.venv/bin/pip install -c constraints.txt -e ".[providers]"   # 或只裝一家：.[openai]、.[anthropic]、.[gemini]
aifindex tools --format openai            # 另有 openai-chat、anthropic、gemini、json
```

```python
from aifindex.tools import call_tool, system_prompt, tool_schemas

tools = tool_schemas("anthropic")                     # 交給模型，預設只有讀取工具
result = call_tool("search_files", {"query": "合約"})  # 模型要求時執行
```

要開放修改索引，寫 `tool_schemas(…, include_write=True)` 和 `call_tool(…, allow_write=True)`。

`examples/` 有三個範例，設好 API key 就能執行。加上 `--allow-write` 才能修改索引。

| 範例 | 環境變數 | 換模型用的環境變數 |
|---|---|---|
| `examples/openai_agent.py` | `OPENAI_API_KEY` | `AIFINDEX_OPENAI_MODEL` |
| `examples/anthropic_agent.py` | `ANTHROPIC_API_KEY` | `AIFINDEX_ANTHROPIC_MODEL` |
| `examples/gemini_agent.py` | `GEMINI_API_KEY` | `AIFINDEX_GEMINI_MODEL` |

```bash
.venv/bin/python examples/gemini_agent.py "找出最近一週改過、跟合約有關的檔案"
```

### 不能呼叫工具的 AI

給它 `INDEX.md`。裡面有資料夾清單、最近改過的檔案路徑和副檔名統計，交出去之前先看過內容。

## 開機自動啟動

要自己執行才會安裝。

| 系統 | 安裝 | 移除 |
|---|---|---|
| macOS | `./scripts/macos/install-autostart.sh` | `./scripts/macos/uninstall-autostart.sh` |
| Linux | `./scripts/linux/install-autostart.sh` | `./scripts/linux/uninstall-autostart.sh` |
| Windows | 工作排程器 → 建立基本工作 → 觸發程序選「登入時」→ 動作選「啟動程式」→ 填 `start.bat` 的完整路徑 | 在工作排程器刪除那個工作 |

## 完全移除

1. 移除開機自動啟動（上表），關掉還開著的視窗。
2. 拿掉 AI 工具裡的設定，例如 `claude mcp remove aifindex --scope user`、`codex mcp remove aifindex`。
3. 用 `aifindex config` 查資料庫的位置，刪除那個資料夾。
4. 刪除下載的 aifindex 資料夾。

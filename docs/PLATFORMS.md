# 各系統注意事項和限制

[回到首頁](../README.md) ｜ [全部指令](COMMANDS.md)

**只在 macOS 測過。** Windows 和 Linux 的腳本有寫，但還沒有測過，遇到問題歡迎開 Issue。

## 資料放在哪裡

| 系統 | 設定檔、資料庫和 `INDEX.md` |
|---|---|
| macOS | `~/Library/Application Support/aifindex/` |
| Linux | `~/.local/share/aifindex/` |
| Windows | `%LOCALAPPDATA%\aifindex\` |

macOS 和 Linux 上，資料夾權限是 700、檔案是 600，同一台電腦的其他帳號讀不到。

環境變數 `AIFINDEX_HOME` 可以換位置，`AIFINDEX_CONFIG` 可以指定設定檔。

## macOS

- 內建的 `python3` 通常是 3.9，不能用。到 [python.org](https://www.python.org/downloads/macos/) 下載，或執行 `brew install python@3.12`。
- 雙擊 `start.command` 出現「無法打開」：到「系統設定 → 隱私權與安全性」，按「強制打開」。或用終端機執行 `./start.sh`。
- **背景程式讀不到「文件」「桌面」「下載」時**：優先縮小範圍，把要索引的資料夾放到其他位置，例如 `~/Work`。不建議給 Python「完整磁碟取用權限」，其他用同一個 Python 的程式也可能拿到權限。
- 開機自動啟動的紀錄檔是 `~/Library/Application Support/aifindex/aifindex.log`。

## Linux（還沒測過）

- Ubuntu、Debian 要另外安裝 `python3-venv`。
- 開機自動啟動優先使用 systemd 使用者服務，沒有的話改用 crontab，再不行就用桌面自動啟動。
- 資料夾很多時，可能超過系統的監聽上限（inotify）。這時會改成每小時檢查一次，並提示怎麼調整：

  ```bash
  echo fs.inotify.max_user_watches=524288 | sudo tee /etc/sysctl.d/90-aifindex.conf
  sudo sysctl --system
  ```

## Windows（還沒測過）

- 用 `start.bat` 啟動。
- 安裝 Python 時，勾選「Add python.exe to PATH」。

## 限制

- **搜不到檔案後面的內容。** 預設只能用檔名、路徑、標籤和備註找。開啟「存文字檔開頭」，也只有大約前 400 字。
- **Word、PDF 只有檔名**，裡面的內容搜不到。
- **資料庫要放在本機硬碟。** 不能放在 NAS、網路磁碟，或 Google Drive、OneDrive、iCloud 的同步資料夾，資料庫可能損毀。
- **適合一個人在一台電腦上使用**，不適合多人共用。
- 1～2 個字的關鍵字用比對的方式找，檔案很多時會比 3 個字以上慢。
- 繁體和簡體不會互相轉換。

## 運作方式

```
你選的資料夾 ──掃描、監聽──▶ files 資料表 ──▶ files_fts（搜尋索引）
                                                   │
                                      tools.py（工具定義和執行）
                                       │           │           │
                                      MCP    aifindex call    function calling
```

- 掃描時比對修改時間和大小，只處理有變動的檔案；不存在的檔案會從索引移除。
- 移除時會把舊內容從資料庫檔清掉（SQLite `secure_delete`）。用專門工具救回硬碟上已刪除的資料，不在處理範圍。
- 雲端硬碟還沒下載的檔案，只記檔名，不會觸發下載。

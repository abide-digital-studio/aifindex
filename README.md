<p align="center">
  <img src="docs/images/banner.png" alt="aifindex：讓 AI 找得到你電腦裡的檔案。搜尋「合約」，列出兩個檔名含合約的檔案" width="100%">
</p>

<p align="center">
  <b>中文</b> ｜ <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="#使用前請先看">使用前請先看</a> ·
  <a href="#快速開始">快速開始</a> ·
  <a href="#接上你的-ai">接上你的 AI</a> ·
  <a href="#找得到什麼">找得到什麼</a> ·
  <a href="#常見問題">常見問題</a>
</p>

先幫你選的資料夾建一份索引，AI 就能用檔名幫你找檔案，不用一層一層翻資料夾。

**MIT 授權，免費使用 ｜ 需要 Python 3.11 以上**

## 使用前請先看

<p align="center">
  <img src="docs/images/flow.png" alt="流程：你選資料夾，索引存在你的電腦；你用的 AI 看得到查詢結果" width="720">
</p>

> [!IMPORTANT]
> 索引存在你的電腦，但 **AI 查到的檔名、位置和修改時間，會交給你用的那家 AI 處理**。如果你開啟了「存開頭文字」，那段文字也會。
> 請只選工作資料夾，不要選放密碼、客戶資料或個人資料的地方。

<details>
<summary><b>完整說明：存了什麼、AI 能做什麼、怎麼停用</b></summary>

- **存了什麼**：索引會記錄檔名、路徑、大小和修改時間。你也可以選擇多存文字檔開頭約 400 字，預設不存。資料庫放在你自己的電腦。
- **誰會看到**：你接上的 AI 查詢時，查到的內容會交給那家 AI 服務處理，並適用它的條款和隱私權政策。
- **先縮小範圍**：只選工作資料夾。不要放入密碼、金鑰、客戶資料、病歷或其他個人資料。預設排除清單不一定擋得住全部機密檔案。
- **檔名有 `token` 的文件不會收錄**：例如 `token.csv`、`github_token.md`。要讓它搜得到，請自己改檔名。
- **公司電腦**：先確認公司允許。
- **AI 能做什麼**：aifindex 給 AI 的功能，預設只能讀取索引。加上 `--allow-write`，才能修改索引裡的標籤和備註，或移除索引。這些功能都不會刪除實際檔案。你的 AI 工具本身能不能改檔案，要看那個工具的設定。
- **怎麼停用**：關掉監聽程式，移除開機自動啟動和 AI 工具裡的設定，再刪除資料庫檔案。位置用 `.venv/bin/aifindex config` 查。
- **責任**：本軟體依現狀提供，沒有任何保證，請自行評估風險。詳見 [LICENSE](LICENSE)。

</details>

## 快速開始

**1. 裝好 Python 3.11 以上**：到 [python.org](https://www.python.org/downloads/) 下載。

**2. 下載並啟動**

```bash
git clone https://github.com/abide-digital-studio/aifindex.git
cd aifindex
./start.sh
```

**3. 照畫面選一個資料夾**，等它掃描完。之後檔案有變動，約 1 秒就更新。

視窗要開著才會持續更新，按 Ctrl+C 結束。

## 接上你的 AI

印出設定，再加進你用的工具。Claude Code、Codex：執行印出的指令；Gemini CLI：合併到它的設定檔。Claude Code 和 Codex 實際接過，Gemini CLI 沒有實測。

```bash
.venv/bin/aifindex mcp-config
```

| 工具 | 只印這一個的設定 |
|---|---|
| Claude Code | `.venv/bin/aifindex mcp-config --client claude-code` |
| Codex | `.venv/bin/aifindex mcp-config --client codex` |
| Gemini CLI | `.venv/bin/aifindex mcp-config --client gemini` |

接好後，直接問 AI：「上週改的合約在哪？」

## 找得到什麼

| 用什麼找 | 可以嗎 |
|---|---|
| 檔名、資料夾名稱（中文 1 個字也可以） | ✅ 可以 |
| 最近幾天改過的檔案 | ✅ 可以 |
| 文字檔開頭約 400 字 | ⚙️ 要自己開啟 |
| 文字檔後面的內容 | ❌ 不行 |
| Word、PDF 裡面的內容 | ❌ 不行，只能用檔名找 |

## 常見問題

<details>
<summary><b>macOS 說無法打開檔案</b></summary>

到「系統設定 → 隱私權與安全性」，按「強制打開」。或照上面的步驟，用終端機執行 `./start.sh`。

</details>

<details>
<summary><b>出現 command not found</b></summary>

指令前面要加上位置：`.venv/bin/aifindex`，而且要先進到 aifindex 資料夾。

</details>

<details>
<summary><b>遇到問題怎麼回報</b></summary>

歡迎開 [Issue](https://github.com/abide-digital-studio/aifindex/issues) 告訴我們，**請不要貼上真實的檔名或路徑**。

</details>

<details>
<summary><b>資料庫可以放在雲端硬碟嗎</b></summary>

不可以。放在 Google Drive、OneDrive、iCloud 或網路磁碟，資料庫可能損毀。

</details>

## 更多文件

- [全部指令](docs/COMMANDS.md)
- [給 AI 看的操作說明](docs/AI_GUIDE.md)
- [各系統注意事項和限制](docs/PLATFORMS.md)
- [開發和測試](AGENTS.md)

## 授權

[MIT](LICENSE) © 2026 常在數位工作室 Abide Digital Studio

---

<p align="center">
  <b>常在數位工作室 Abide Digital Studio</b><br>
  <a href="https://abide-digital-studio.com">官網</a> ·
  <a href="https://www.threads.com/@abide_digital_studio">Threads</a> ·
  <a href="https://www.instagram.com/abide_digital_studio/">Instagram</a> ·
  LINE 官方帳號 @617qogeb
</p>

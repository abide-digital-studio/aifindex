<p align="center">
  <img src="docs/images/banner.en.png" alt="aifindex: help AI find the files on your computer. A search for “contract” lists two files with contract in the name" width="100%">
</p>

<p align="center">
  <a href="README.md">中文</a> ｜ <b>English</b>
</p>

<p align="center">
  <a href="#read-this-before-you-start">Read this first</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#connect-your-ai">Connect your AI</a> ·
  <a href="#what-it-can-find">What it can find</a> ·
  <a href="#faq">FAQ</a>
</p>

aifindex builds an index of the folders you choose, so an AI tool can find files by name instead of digging through folders one by one.

**Free to use under the MIT License ｜ Requires Python 3.11 or later**

## Read this before you start

<p align="center">
  <img src="docs/images/flow.en.png" alt="How it works: you pick a folder, the index stays on your computer, and the AI you use sees the search results" width="720">
</p>

> [!IMPORTANT]
> The index stays on your computer, but **the file names, locations and modification times that the AI finds are sent to the AI provider you use**. If you turn on storing the opening text, that text is sent too.
> Choose work folders only. Do not include folders with passwords, client data or personal data.

<details>
<summary><b>Full details: what is stored, what the AI can do, how to stop</b></summary>

- **What is stored:** The index records file names, paths, sizes and modification times. You can choose to also store roughly the first 400 characters of text files; this is off by default. The database stays on your own computer.
- **Who can see it:** When an AI tool you connect queries the index, the results are sent to that AI provider and handled under its own terms and privacy policy.
- **Limit the scope first:** Index only your work folders. Do not include passwords, keys, client data, medical records or other personal data. The default exclusion list may not catch every sensitive file.
- **Documents with `token` in the file name are not indexed:** for example `token.csv` or `github_token.md`. Rename the file if you want it to be searchable.
- **Work computers:** Check that your employer allows it first.
- **What the AI can do:** By default, the tools aifindex gives the AI can only read the index. With `--allow-write`, they can also edit tags and notes in the index and remove index entries. They do not delete your actual files. Whether your AI tool can change files by itself depends on that tool's own settings.
- **How to stop using it:** Stop the watcher, remove the auto-start entry and the settings in your AI tools, then delete the database file. Run `.venv/bin/aifindex config` to find its location.
- **No warranty:** This software is provided "as is", without warranty of any kind. Use it at your own risk. See [LICENSE](LICENSE).

</details>

## Quick start

**1. Install Python 3.11 or later** from [python.org](https://www.python.org/downloads/).

**2. Download and start**

```bash
git clone https://github.com/abide-digital-studio/aifindex.git
cd aifindex
./start.sh
```

**3. Choose a folder when asked**, then wait for the scan to finish. After that, file changes show up in about 1 second.

On-screen messages are currently in Chinese.

Keep the window open to keep the index up to date. Press Ctrl+C to stop.

## Connect your AI

Print the settings, then add them to your tool. For Claude Code and Codex, run the command it prints. For Gemini CLI, merge the output into its settings file. Claude Code and Codex have been tested with a real connection. Gemini CLI has not been tested.

```bash
.venv/bin/aifindex mcp-config
```

| Tool | Print only this tool's settings |
|---|---|
| Claude Code | `.venv/bin/aifindex mcp-config --client claude-code` |
| Codex | `.venv/bin/aifindex mcp-config --client codex` |
| Gemini CLI | `.venv/bin/aifindex mcp-config --client gemini` |

Then just ask: “Where is the contract I edited last week?”

## What it can find

| Search by | Supported |
|---|---|
| File and folder names (even a single Chinese character) | ✅ Yes |
| Files changed in the last few days | ✅ Yes |
| Roughly the first 400 characters of text files | ⚙️ Only if you turn it on |
| The rest of a text file | ❌ No |
| Text inside Word and PDF files | ❌ No, by file name only |

## FAQ

<details>
<summary><b>macOS says the file cannot be opened</b></summary>

Go to System Settings → Privacy & Security and click Open Anyway. Or follow the steps above and run `./start.sh` in Terminal.

</details>

<details>
<summary><b>I get “command not found”</b></summary>

Use the full command, `.venv/bin/aifindex`, and run it from inside the aifindex folder.

</details>

<details>
<summary><b>How do I report a problem?</b></summary>

Please open an [issue](https://github.com/abide-digital-studio/aifindex/issues). **Do not paste real file names or paths.**

</details>

<details>
<summary><b>Can I keep the database in a cloud folder?</b></summary>

No. The database may become corrupted if you keep it in Google Drive, OneDrive, iCloud or on a network drive.

</details>

## More documentation (in Chinese)

- [All commands](docs/COMMANDS.md)
- [Guide for AI tools](docs/AI_GUIDE.md)
- [Platform notes and limitations](docs/PLATFORMS.md)
- [Development and testing](AGENTS.md)

## License

[MIT](LICENSE) © 2026 常在數位工作室 Abide Digital Studio

---

<p align="center">
  <b>Abide Digital Studio</b><br>
  <a href="https://abide-digital-studio.com">Website</a> ·
  <a href="https://www.threads.com/@abide_digital_studio">Threads</a> ·
  <a href="https://www.instagram.com/abide_digital_studio/">Instagram</a> ·
  LINE Official Account @617qogeb
</p>

"""內建的排除清單和機密內容檢查。

清單寫死在程式裡，設定檔只能再加，不能拿掉。
檔名清單擋不完所有機密檔，所以存內容之前還會用 looks_sensitive() 再檢查一次。
"""

from __future__ import annotations

import fnmatch
import re
import unicodedata

# 規則有變動就加 1：下次掃描會重新讀取已存的內容，套用新規則
RULES_VERSION = 2

# 所有 . 開頭的資料夾一律排除（見 is_hidden），這裡只列其他的
EXCLUDE_DIRS = (
    # 套件、建置產物
    "node_modules", "venv", "env", "__pycache__", "dist", "build", "out", "target",
    "bower_components", "vendor", "Pods", "DerivedData",
    # 系統與程式資料夾
    "AppData", "Library", "Application Data", "$RECYCLE.BIN", "System Volume Information",
    # 機密資料夾
    "secrets",
)

# 登入、金鑰、密碼、證件：完全不進索引，連檔名都不記
SENSITIVE_FILES = (
    # 環境設定
    ".env", ".env.*", "*.env", "*.env.*", "env.txt", ".envrc", ".dev.vars*", "*.tfvars", "*.tfstate*",
    # 金鑰、憑證
    "*.pem", "*.key", "*.pfx", "*.p12", "*.crt", "*.cer", "*.kdbx", "*.keychain*", "*.ovpn",
    "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*", "*apikey*", "*api_key*", "*api-key*",
    "*secret*", "*金鑰*", "*密鑰*", "*密钥*", "*service-account*.json", "*service_account*.json",
    "*.jks", "*.keystore", "*.ppk", "*.p8", "*.gpg", "*.asc",
    "*wallet*seed*", "*seed*phrase*", "*助記詞*", "wallet.dat",
    # 密碼
    "*密碼*", "*密码*", "*帳密*", "*帳號*", "*账号*", "*帐号*", "*password*", "*passwd*", "*credential*",
    "帳戶.txt", "账户.txt", "logins.json", "bitwarden*.json", "*.1pux",
    "*recovery*code*", "*backup*code*", "*備用碼*", "*备用码*", "*復原碼*", "*恢复码*",
    # 登入檔
    ".netrc", "_netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", ".my.cnf",
    ".htpasswd", ".claude.json*", "openclaw.json*", "*.token", "*.tokens", "token.pickle", ".*_history",
    "cookies.sqlite", ".s3cfg", ".boto", ".vault-token", ".terraformrc", "rclone.conf", "wp-config.php",
    # 證件
    "*身分證*", "*身份證*", "*身份证*", "*護照*", "*护照*", "*健保卡*", "*居留證*", "*居留证*", "*駕照*", "*驾照*",
    "*存摺*", "*存折*", "*戶口名簿*",
)

# 這些字只有在文件檔或沒有副檔名時才擋，程式碼檔（token.py、auth.ts）照常收錄
_DOC_EXTS = frozenset(("", "txt", "json", "csv", "tsv", "yaml", "yml", "md", "ini", "cfg", "conf", "toml", "xml",
                       "log", "rtf"))
_DOC_NAMES = re.compile(
    # 設計用的 design-tokens、design_token 和 AI 模型的 tokenizer 不是登入用的 token
    r"(?!design[-_]tokens?(?![a-z])|tokenizer).*token.*"
    r"|(?:.*_)?key|pass|pw|pwd|auth|oauth.*|.*cookies.*",
    re.DOTALL)

# 暫存檔、系統檔
NOISE_FILES = (
    "*.tmp", "~$*", ".DS_Store", "Thumbs.db", "desktop.ini",
    "*.db-wal", "*.db-shm", "*.sqlite-wal", "*.sqlite-shm",
)

EXCLUDE_FILES = SENSITIVE_FILES + NOISE_FILES


def fold(name: str) -> str:
    """比對前先統一大小寫和全形／半形，避免「ＰＡＳＳＷＯＲＤ」這種寫法漏掉。"""
    return name.lower() if name.isascii() else unicodedata.normalize("NFKC", name).lower()


def compile_patterns(patterns) -> re.Pattern[str]:
    parts = [f"(?:{fnmatch.translate(fold(p))})" for p in patterns if p]
    return re.compile("|".join(parts) if parts else r"(?!)")


def is_secret_document(name: str) -> bool:
    """token.csv、access_token、key.yaml 這類檔名回傳 True。name 要先經過 fold()。"""
    stem, _, ext = name.rpartition(".")
    if not stem:  # 沒有副檔名，或像 .token 這種點開頭的檔名
        stem, ext = name, ""
    return ext in _DOC_EXTS and bool(_DOC_NAMES.fullmatch(stem))


def is_hidden(dir_name: str) -> bool:
    return dir_name.startswith(".") and dir_name not in (".", "..")


_CONTENT = re.compile(
    "|".join((
        # 常見服務的金鑰格式
        r"\bsk-[A-Za-z0-9_\-]{16,}", r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}", r"\bgh[opsur]_[A-Za-z0-9]{20,}",
        r"\bgithub_pat_", r"\bglpat-", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}", r"\bxox[abeoprs]-", r"\bAIza[0-9A-Za-z_\-]{20,}",
        r"\bya29\.", r"\bGOCSPX-", r"\bre_[A-Za-z0-9]{8,}_", r"\bnpm_[A-Za-z0-9]{20,}", r"\bpypi-[A-Za-z0-9_\-]{20,}",
        r"\bhf_[A-Za-z0-9]{20,}",
        r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ", r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY", r"\bBearer\s+[A-Za-z0-9_\-.=]{16,}",
        # 網址裡的帳號密碼
        r"://[^\s/:@]+:[^\s/@]+@",
        # 提到密碼就不存，不管有沒有寫出值：這樣 AI 搜「密碼」時，一定拿不到內容
        r"passw(?:or)?d|passphrase|passcode|密碼|密码|帳密|口令|通行碼|金鑰|密鑰|密钥",
        r"助記詞|助记词|seed phrase|recovery phrase|mnemonic",
        # 「名稱＝值」的寫法，名稱後面可以有引號和其他字
        r"(?:pwd|secret|token|api[_\- ]?key|access[_\- ]?key|private[_\- ]?key|credentials?)"
        r"[A-Za-z0-9_\-]*[\"'`]?\s*(?:[:=]|\bis\b)",
        # DB_PASS=…、pass: …、<Pass>…，以及瀏覽器匯出的 cookie 檔。bypass、compass 不會被誤擋
        r"(?<![A-Za-z])pass[\"'`]?\s*[:=]|_pass[\"'`]?\s*[:=]|<pass(?:word)?\b|# (?:Netscape )?HTTP Cookie File",
        # 臺灣身分證字號、居留證號
        r"(?<![A-Za-z0-9])[A-Z][1289]\d{8}(?!\d)",
    )),
    re.IGNORECASE,
)


def looks_sensitive(text: str) -> bool:
    """內容像密碼、金鑰或證件號碼就回傳 True。寧可多擋，被擋的檔案還是可以用檔名找到。"""
    return bool(_CONTENT.search(unicodedata.normalize("NFKC", text)))

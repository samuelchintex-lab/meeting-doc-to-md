# meeting-doc-to-md

Antigravity 自訂技能：將會議錄音（`.qta` / `.m4a`）、`.pptx`、`.pdf`、圖片與純文字筆記在本地預處理後，透過 Antigravity 多模態能力整理為結構化簡體中文 Markdown 檔案（無外部 API 呼叫）。

## 目錄結構

```text
meeting-doc-to-md/
├── SKILL.md                 # Antigravity 技能規則與流程說明
├── README.md                # 本安裝與遷移說明
├── requirements.txt         # Python 依賴套件清單
├── .gitignore               # 排除 .venv、快取與暫存檔
└── scripts/
    └── extract_to_md.py     # PDF / PPTX / 圖片本地預提取腳本
```

## 在新電腦安裝步驟

### 1. 下載技能到 Antigravity 技能目錄

**macOS / Linux：**
```bash
mkdir -p ~/.gemini/config/skills
git clone https://github.com/samuelchintex-lab/meeting-doc-to-md.git ~/.gemini/config/skills/meeting-doc-to-md
```

**Windows (PowerShell)：**
```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.gemini\config\skills" | Out-Null
git clone https://github.com/samuelchintex-lab/meeting-doc-to-md.git "$env:USERPROFILE\.gemini\config\skills\meeting-doc-to-md"
```

### 2. 建立 Python 虛擬環境並安裝依賴

**macOS / Linux：**
```bash
cd ~/.gemini/config/skills/meeting-doc-to-md
python3 -m venv scripts/.venv
scripts/.venv/bin/pip install -r requirements.txt
```

**Windows (PowerShell)：**
```powershell
cd "$env:USERPROFILE\.gemini\config\skills\meeting-doc-to-md"
python -m venv scripts\.venv
.\scripts\.venv\Scripts\pip install -r requirements.txt
```

### 3. 安裝 `ffmpeg`（處理 `.qta` / `.m4a` 錄音用）

* **macOS**：`brew install ffmpeg`
* **Windows**：`winget install Gyan.FFmpeg`

### 4. 建立預設輸入與輸出資料夾

**macOS / Linux：**
```bash
mkdir -p ~/Documents/音频或ppt原档 ~/Documents/工作会议记录草稿
```

完成後，重開一個新的 Antigravity 對話即可自動載入本技能。

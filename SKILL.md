---
name: meeting-doc-to-md
description: >-
  Convert Apple Voice Memos (.qta/.m4a) recordings, PPTX, PDF, images, or
  meeting notes into structured Simplified Chinese Markdown files, using local
  ffmpeg transcoding/splitting and local Python extraction (no external API
  calls) plus Antigravity's built-in multimodal reading. Supports mixed
  audio + document/image meeting inputs. Default input directory is
  ~/Documents/音频或ppt原档/ (prioritizing files explicitly provided or
  attached in chat) and default output directory is
  ~/Documents/工作会议记录草稿/.
---

# 会议录音与文档转 Markdown 技能（Meeting & Doc to MD）

本技能整合了**会议录音转会议记录**与**本地文档转 Markdown**能力，支持将 **`.qta` / `.m4a` 录音、`.pptx`、`.pdf`、图片（`.png`/`.jpg`/`.jpeg`/`.webp`）以及纯文本笔记（`.txt`/`.md`）** 单独或组合整理为结构化**简体中文** Markdown 档案。**全程本地运行，不调用外部 API。**

---

## 输入与输出约定

1. **默认输入路径**：
   - `~/Documents/音频或ppt原档/`
   - **优先处理**用户在当前对话中直接上传、附带（`@` 引用）或明确指定路径的文件/目录（不受默认输入目录限制）。
   - 若用户未指明具体文件或路径，则自动检查默认输入目录 `~/Documents/音频或ppt原档/` 中的待处理文件。
2. **默认输出路径**：
   - `~/Documents/工作会议记录草稿/`（若用户另行指定输出路径，则以用户指定为准）。
3. **输出文件名规范**：
   - **会议类**（含录音、会议文本/纪要整理，或「录音 + PPT/PDF/图片附件」组合）：
     `<YYYYMMDD>_<地点>_<与会者>_<会议内容简写>.md`
     例如：`20261202_TSPV_研发Moon_布种中文名称标准化与钉钉小工具开发.md`
     （若多段录音合并为同一份会议记录，仍输出单一 `.md`，并在标头注明所有音讯来源。）
   - **纯文档类**（仅转换 PPT、PDF 或图片）：
     `<原文件名>.md`
4. **中间文件处理**：
   - `.qta` / `.m4a` 转码生成的 `.mp3` **保留在原录音同目录**。
   - 长录音分段产物（`part_XX.mp3`）、文档提取草稿（`*_raw.md`）与临时提取图片（`_extracted_images/`）统一存放在对话 `scratch/` 目录中，**成稿核对完成后自动清理**，保持输出目录整洁。

---

## 分类处理流程

### 一、会议录音（`.qta` / `.m4a`）及多模态混合会议资料

#### 步骤 1：检查输入音频
若用户提供的是文件夹，先列出其中的待处理文件：
```bash
ls -lh "<用户指定的输入目录>"
```

#### 步骤 2：使用 `ffmpeg` 转为标准 `.mp3`
先用 `ffprobe` 检查音讯时长、音轨与 `creation_time`（用户未提供日期时可作为日期参考），再转码为单声道 `64kbps` MP3（兼顾语音清晰度与体积），输出到原录音同目录：
```bash
ffprobe -hide_banner -i "<输入档>"
# .qta（QuickTime Audio）多音轨容器：
ffmpeg -y -hide_banner -loglevel error -i "<输入.qta>" -map 0:0 -ac 1 -b:a 64k "<原目录>/<原文件名>.mp3"
# .m4a（单音轨）可省略 -map 0:0：
ffmpeg -y -hide_banner -loglevel error -i "<输入.m4a>" -ac 1 -b:a 64k "<原目录>/<原文件名>.mp3"
```

#### 步骤 2.5：长录音自动分段（超过约 45 分钟）
若转出的 `.mp3` 时长超过 **45 分钟**（或文件超过约 `25 MB`），为确保 `read_file` 完整读取不遗漏，在对话 `scratch/audio_parts/` 目录中无损分段（每段约 43 分钟 / `2600` 秒）：
```bash
mkdir -p "<scratch目录>/audio_parts"
ffmpeg -y -hide_banner -loglevel error -i "<原目录>/<原文件名>.mp3" -f segment -segment_time 2600 -c copy "<scratch目录>/audio_parts/part_%02d.mp3"
```

#### 步骤 3：确认会议基本信息
若用户尚未提供以下信息，先回报转码结果（文件名、大小、时长），并请用户补充：
- **时间**（`YYYY/MM/DD`，未提供时可先参考 `ffprobe` 中的 `creation_time`）
- **地点**
- **对话人 / 与会者**
- **会议内容简述**
- **多段录音时**：确认合并为同一份或分开产出
- **关联附件**（若有）：同步提供的 `.pptx`、`.pdf`、图片或笔记

#### 步骤 4：读取音讯并交叉核对附件
1. 使用 `read_file` 直接读取 `.mp3`（若已分段则并行读取 `part_00.mp3`、`part_01.mp3`...）。
2. 若同时附带 `.pptx` / `.pdf`，先按下方「二、PPT 与 PDF」运行本地脚本提取原生文字与表格，再与音讯内容及图片附件交叉比对。

#### 步骤 5：产出结构化会议记录（`.md`）
按命名规范写入 `~/Documents/工作会议记录草稿/<YYYYMMDD>_<地点>_<与会者>_<会议内容简写>.md`，结构包含：
1. **基本信息标头**：会议时间、地点、与会人员、会议主题、音讯及附件来源。
2. **核心议题分节整理**：按讨论主题分段，条列现状痛点、决议事项、技术/商务细节与明确数字。
3. **附件资料摘要**（若有）：将附件中的关键数据、规则或表格整理为标准 Markdown 表格。
4. **后续待办事项（Action Items）**：以表格列出 `负责人 | 待办事项 | 备注 / 时程`。
5. 成稿后清理 `scratch/` 中的临时分段与草稿。

---

### 二、PPT（`.pptx`）与 PDF（`.pdf`）

1. **先用本地脚本提取原生内容**（草稿输出到 `scratch/`）：
   ```bash
   ~/.gemini/config/skills/meeting-doc-to-md/scripts/.venv/bin/python \
     ~/.gemini/config/skills/meeting-doc-to-md/scripts/extract_to_md.py \
     "<输入文件绝对路径>" \
     "<scratch目录>/<原文件名>_raw.md"
   ```
   *(若工作区目录已被移动/删除导致终端命令 `run_command` 无法执行，对于 `.pdf` 文件可直接改用内置 `read_file` 读取页面内容与图像作为兜底方案；`.pptx` 文件则需在有效工作区目录的新对话中运行脚本。)*
2. **读取草稿并按需视觉核对**：
   - 使用 `read_file` 分段读取生成的 `_raw.md`。
   - 若某页包含 `[页面渲染图]` 或 `[内嵌图片]`（如扫描件、截图型表格或现场照片），使用 `read_file` 直接查看对应 `.png` 图片核对细节。
3. **按下方“三大核心防错准则”整理并写入最终 `.md`**：
   - 纯文档输出至 `~/Documents/工作会议记录草稿/<原文件名>.md`（保留清晰的 `## [Page N]` 标题与所属部门/期间/指标摘要）。
   - 完成后清理 `scratch/` 下的 `_raw.md` 与 `_extracted_images/`。

---

### 三、图片（`.png` / `.jpg` / `.jpeg` / `.webp`）

* 无需运行脚本（批量索引时除外），直接用 `read_file` 读取图片内容，结合三大核心防错准则整理为标准 Markdown 表格与正文，写入目标 `.md` 文件。

---

### 四、纯文本 / 既有笔记（`.txt` / `.md`）

* 无需运行 Python 脚本，直接用 `read_file` 读取原文，按「会议概况、核心结论、数据指标表格化、风险与待办清单」结构整理为流畅的简体中文 Markdown 并保存。

---

## 三大核心防错准则（所有成稿必须遵守）

1. **原生向量文字绝对优先原则（Native Text Grounding）**
   - 脚本提取的原生文字与原生图表 XML 数值精确度为 100%。
   - 专有名词、合约代码（如 `T/T 14 days`、`L/C AT SIGHT`）、人名、数字必须以原生文字为准，不得因视觉误判而修改。
2. **零推测原则（Strict Grounding）**
   - 录音或原文未明确记载的职衔、人名关系、数字或结论，一律严格按原始信息输出，绝不擅自脑补（如原文仅写“主持人：王冲”，不可擅自改为“总经理 王冲”）。
   - 若基于数据做出运营推论，必须显式标注：`（此为基于数据之推测，非原文直接标注）`。
3. **图表数据彻底表格化与简体中文输出**
   - 表格与统计图数值一律整理为标准 Markdown Table，并在图表还原上方注明 `**[图表资料还原]**`。
   - 现场巡查或稽核照片用 `> [现场图片] 简短描述图片内容` 标注。
   - 统一使用**简体中文**输出，保留企业专有英文缩写（如 `TSP`、`TSPV`、`TST`、`QC`、`QA`、`KI`、`A&F`、`Adidas`、`GAP`、`AEO`、`LBS`、`USD`、`kg`、`m³`、`kWh`）。

---

## 环境异常与降级处理

- **工作区目录不存在导致终端命令无法执行**（例如原工作区文件夹被重命名、移动或删除，导致 `run_command` 报 `no such directory`）：
  1. **不要重复重试 `run_command`**。
  2. **`.pdf` / 图片 / 纯文本（`.txt`/`.md`）**：直接改用内置 `read_file` 读取原文件完成识别与整理，并通过 `write_file` 输出成稿。
  3. **`.qta` / `.m4a` 录音或 `.pptx`**：因必须依赖本地 `ffmpeg` 或 `extract_to_md.py` 脚本处理，需明确告知用户当前对话绑定的工作区目录已失效，请恢复目录或打开绑定有效工作区的新对话后重新执行。

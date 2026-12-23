# DocTransSuite

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/GUI-PySide6-41cd52.svg)](https://doc.qt.io/qtforpython-6/)
[![Ollama](https://img.shields.io/badge/LLM-Ollama-black.svg)](https://ollama.com/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[![License](https://img.shields.io/badge/License-Non--Commercial-red.svg)](LICENSE)

> ⚠️ **非商业使用声明 / Non-Commercial Notice**
> 本项目仅限个人学习、研究及非商业用途。**未经作者书面授权，禁止任何形式的商业使用**（包括但不限于商业软件集成、付费服务、企业内部生产环境部署、二次销售等）。
> This project is for personal study, research, and non-commercial use only. **Commercial use of any kind is prohibited without written permission from the author.**

<p align="center">
  <a href="#-中文说明"><b>中文</b></a> &nbsp;|&nbsp; <a href="#-english"><b>English</b></a>
</p>

---

<a id="-中文说明"></a>

## 🇨🇳 中文说明

**DocTransSuite** 是一款面向离线环境的本地文档英译中桌面工具，支持 TXT、DOCX 和 PDF（OCR）三种格式，内置版面分析、跨块断句合并与本地大模型翻译，保护数据隐私。

### 📥 下载

| 文件 | 下载链接 | 提取码 |
| :--- | :---: | :---: |
| **软件安装包** `DocTransSuite_Offline.zip` | [点击下载](https://pan.baidu.com/s/1xYcu9-yQ5roTyyUHrHZdBQ?pwd=g4mt) | `g4mt` |
| **本地模型** `Hy-MT2-1.8B-Q4_K_M.gguf` | [点击下载](https://pan.baidu.com/s/1nToEW_6ODgqzP46Bna0BhQ?pwd=b7c4) | `b7c4` |

### ✨ 功能特性

- **多格式支持**：TXT、DOCX、PDF 扫描件/文本版。
- **PDF 智能解析**：
  - 基于 `RapidOCR` 的离线 OCR 识别，低置信度自动 300 DPI 重试。
  - 版面分析区分页眉、页脚、标题、正文、项目符号，过滤页码与文档编号。
  - 跨页/跨块断句自动合并，保持长句语义连贯。
- **DOCX 结构保留**：直接修改底层 XML，完整保留页眉、页脚、页码域、脚注与尾注。
- **本地大模型翻译**：通过 Ollama 调用本地模型（默认 `doc-en-zh`），支持翻译缓存、失败自动重试与降级。
- **离线安装包**：采用“轻量安装器 + 外部数据包”方案，一键安装 Ollama 并自动导入本地 GGUF 模型。
- **现代界面**：基于 PySide6 的统一卡片式浅色主题，支持进度条、日志输出与取消任务。

### 📁 项目结构

```text
DocTransSuite/
├── app/
│   ├── assets/
│   ├── main.py
│   ├── app_qt.py
│   ├── app_docx.py
│   ├── app_pdf.py
│   ├── pdf_ocr_engine.py
│   ├── pdf_layout.py
│   ├── pdf_translate.py
│   ├── translator_core.py
│   ├── ui_style.py
│   └── requirements.txt
└── models/
    ├── Modelfile
    └── Hy-MT2-1.8B-Q4_K_M.gguf
```

### 🚀 源码运行

1. **环境要求**：Python 3.10+，Windows 10/11 x64。

2. **安装依赖**：

   ```bash
   pip install -r app/requirements.txt
   ```

3. **启动 Ollama**：
   确保本地服务运行在 `http://127.0.0.1:11434`。

4. **导入模型**（首次）：

   ```bash
   cd models
   ollama create doc-en-zh -f Modelfile
   ```

5. **启动程序**：

   ```bash
   python app/main.py
   ```

### 📦 离线安装包

```text
DocTransSuite_Offline/
├── DocTransSuite_Setup.exe
├── data/
│   ├── app/
│   ├── models/
│   └── ollama/OllamaSetup.exe
└── 安装说明.txt
```

安装器会自动：

1. 复制 `data/app`、`data/models`。
2. 静默安装 Ollama。
3. 启动 Ollama 并导入 `doc-en-zh`。
4. 创建快捷方式。

### 🔧 环境变量

| 变量名                          | 默认值                                | 说明          |
| :------------------------------ | :------------------------------------ | :------------ |
| `DOC_TRANS_MODEL`               | `doc-en-zh`                           | Ollama 模型名 |
| `DOC_TRANS_OLLAMA_URL`          | `http://127.0.0.1:11434/api/chat`     | TXT/DOCX 接口 |
| `DOC_TRANS_OLLAMA_GENERATE_URL` | `http://127.0.0.1:11434/api/generate` | PDF 接口      |

> ### 📄 许可证与使用限制
>
> 本项目仅限**个人学习、研究及非商业用途**，**禁止商业使用**。
>
> - 允许：个人学习、学术研究、非营利性内部使用、二次修改后非商用分享。
> - 禁止：商业软件集成、付费服务、企业内部生产环境部署、二次销售、以本项目为基础提供商业托管服务等。
> - 商业授权：如需商用，请联系作者获取书面授权。
>
> 未经授权进行商业使用的，作者保留追究相关责任的权利。

### 💬 反馈与支持

如有任何问题、Bug 反馈或安装使用疑问，欢迎直接在本仓库提交 **Issue** 或留言，我会尽快回复。

<p align="right"><a href="#-english">⬇ English Version</a></p>

---

<a id="-english"></a>

## 🇬🇧 English

**DocTransSuite** is a desktop application for offline English-to-Chinese document translation. It supports TXT, DOCX, and PDF (with OCR & layout analysis), powered by local LLMs via Ollama for full data privacy.

### 📥 Download

| File | Link | Code |
| :--- | :---: | :---: |
| **Installer** `DocTransSuite_Offline.zip` | [Download](https://pan.baidu.com/s/1xYcu9-yQ5roTyyUHrHZdBQ?pwd=g4mt) | `g4mt` |
| **Local Model** `Hy-MT2-1.8B-Q4_K_M.gguf` | [Download](https://pan.baidu.com/s/1nToEW_6ODgqzP46Bna0BhQ?pwd=b7c4) | `b7c4` |

### ✨ Features

- **Multi-format Support**: TXT, DOCX, and PDF.
- **Smart PDF Processing**:
  - Offline OCR via `RapidOCR`, automatic 300 DPI retry on low confidence.
  - Layout analysis for headers, footers, headings, body text, and bullets.
  - Cross-page/cross-block sentence merging.
- **DOCX Structure Preservation**: XML-level write-back keeping headers, footers, page number fields, footnotes, and endnotes intact.
- **Local LLM Translation**: Ollama-based local model (default `doc-en-zh`), with caching, retries, and fallback.
- **Offline Installer**: Lightweight installer + external data package, auto-installs Ollama and imports local GGUF models.
- **Modern UI**: PySide6 unified card-style light theme with progress bar, logs, and cancel support.

### 📁 Project Structure

```text
DocTransSuite/
├── app/
│   ├── assets/
│   ├── main.py
│   ├── app_qt.py
│   ├── app_docx.py
│   ├── app_pdf.py
│   ├── pdf_ocr_engine.py
│   ├── pdf_layout.py
│   ├── pdf_translate.py
│   ├── translator_core.py
│   ├── ui_style.py
│   └── requirements.txt
└── models/
    ├── Modelfile
    └── Hy-MT2-1.8B-Q4_K_M.gguf
```

### 🚀 Run from Source

1. **Requirements**: Python 3.10+, Windows 10/11 x64.

2. **Install dependencies**:

   ```bash
   pip install -r app/requirements.txt
   ```

3. **Start Ollama**:
   Ensure service is running at `http://127.0.0.1:11434`.

4. **Import model** (first time):

   ```bash
   cd models
   ollama create doc-en-zh -f Modelfile
   ```

5. **Launch**:

   ```bash
   python app/main.py
   ```

### 📦 Offline Installer

```text
DocTransSuite_Offline/
├── DocTransSuite_Setup.exe
├── data/
│   ├── app/
│   ├── models/
│   └── ollama/OllamaSetup.exe
└── INSTALL.txt
```

The installer will:

1. Copy `data/app` and `data/models`.
2. Silently install Ollama.
3. Start Ollama and import `doc-en-zh`.
4. Create shortcuts.

### 🔧 Environment Variables

| Variable                        | Default                               | Description       |
| :------------------------------ | :------------------------------------ | :---------------- |
| `DOC_TRANS_MODEL`               | `doc-en-zh`                           | Ollama model name |
| `DOC_TRANS_OLLAMA_URL`          | `http://127.0.0.1:11434/api/chat`     | TXT/DOCX endpoint |
| `DOC_TRANS_OLLAMA_GENERATE_URL` | `http://127.0.0.1:11434/api/generate` | PDF endpoint      |

### 📄 License & Usage Restrictions

This project is for **personal study, research, and non-commercial use only**. **Commercial use is prohibited.**

- **Allowed**: personal learning, academic research, non-profit internal use, modified non-commercial sharing.
- **Prohibited**: commercial software integration, paid services, enterprise production deployment, resale, or commercial hosting based on this project.
- **Commercial licensing**: contact the author for written authorization.

The author reserves the right to pursue liability for unauthorized commercial use.

### 💬 Feedback & Support

If you have any questions, bug reports, or installation issues, please open an **Issue** or leave a comment in this repository. I will reply as soon as possible.

<p align="right"><a href="#-中文说明">⬆ 中文说明</a></p>

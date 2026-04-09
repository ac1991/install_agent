# InstallAgent 🤖

[![Python 3.x](https://img.shields.io/badge/python-3.x-blue.svg)](https://www.python.org/)
[![Windows Only](https://img.shields.io/badge/os-Windows-green.svg)]()
[![LLM Powered](https://img.shields.io/badge/AI-LLM_Powered-orange.svg)]()

> [中文版](README_zh.md) | English Version

---

### 📖 Introduction
**InstallAgent** is an intelligent installation and configuration assistant exclusively built for Windows, powered by **Large Language Models (LLM) and a Multi-Agent collaborative architecture**.

Say goodbye to the tedious process of "searching official sites -> downloading -> finding paths -> clicking next -> manually configuring environment variables -> restarting terminals". Just input a natural language command (e.g., "Help me install Python and set up the environment"), and InstallAgent will automatically handle intent parsing, dependency pre-checking, downloading, silent installation with privilege escalation, and instant registry environment variable modifications.

### ✨ Key Features
- **🗣️ Natural Language Understanding (NLU)**: Understands fuzzy spoken language and automatically converts it into installation (`install_and_config`), uninstallation (`uninstall_only`), or environment configuration (`config_only`) tasks.
- **🤖 Multi-Agent Collaboration**:
  - **🧠 OrchestratorAgent (Brain)**: Handles intent parsing, task orchestration, and global memory management.
  - **🛠️ InstallerAgent (Worker)**: Responsible for finding direct links, downloading, bypassing crawlers, UAC privilege escalation for silent installs, and silent uninstallations via Winget/npm.
  - **⚙️ EnvConfigAgent (Config)**: Scans local registries and seamlessly injects paths into the `PATH` environment variable, broadcasting `WM_SETTINGCHANGE` globally for instant effect.
  - **🕵️ CheckerAgent (Detective)**: Manages pre-installation dependency checks and post-installation multi-dimensional closed-loop verification based on LLM-generated dynamic `verify_cmd`.
- **🧠 Memory System**: Built-in short-term and long-term memory (persisted as JSONL) to automatically learn and record user preferences and historical installation experiences, dynamically injecting context into subsequent sessions.
- **🔄 Dynamic Error Retry Loop**: Powered by RAG search enhancement and LLM dynamic planning, it automatically retries with alternative package names or performs deep searches upon installation failures.
- **⚡ Silent Install & Instant Effect**: Automatically infers silent parameters and penetrates UAC. Environment variables take effect immediately without needing a system or terminal restart.

### 🚀 Installation & Usage

1. **Clone the repository**
   ```bash
   git clone <repository_url>
   cd installagent
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Environment Configuration**
   Copy `.env.example` to `.env` and configure your LLM API Key (currently defaults to MiniMax's Anthropic-compatible API):
   ```env
   MINIMAX_API_KEY=your_api_key_here
   MINIMAX_MODEL=abab6.5s-chat
   ```

4. **Run**
   ```bash
   # Interactive mode
   python main.py
   
   # Single command mode
   python main.py "Install Node.js for me"
   ```

### 📦 Packaging to EXE
The project is configured with PyInstaller to package the core logic into a single standalone executable:
```bash
pyinstaller InstallAgent.spec
```
The generated `InstallAgent.exe` can run on other Windows machines directly without requiring a Python environment.

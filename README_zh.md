# InstallAgent 🤖

[![Python 3.x](https://img.shields.io/badge/python-3.x-blue.svg)](https://www.python.org/)
[![Windows Only](https://img.shields.io/badge/os-Windows-green.svg)]()
[![LLM Powered](https://img.shields.io/badge/AI-LLM_Powered-orange.svg)]()

> 中文版 | [English Version](README.md)

---

### 📖 项目简介
**InstallAgent** 是一款专为 Windows 环境打造的**基于大语言模型 (LLM) 和多 Agent 协同架构的智能安装与配置助手**。

告别繁琐的“搜索官网 -> 下载 -> 寻找安装路径 -> 点击安装 -> 手动配置系统环境变量 -> 重启终端”流程。只需输入一句自然语言（例如：“帮我装个 Python 并配好环境”），InstallAgent 即可全自动完成意图解析、依赖预检、下载、提权静默安装以及注册表环境变量的即时生效修改。

### ✨ 核心特性
- **🗣️ 自然语言交互 (NLU)**：听懂人类的模糊口语，自动转化为安装 (`install_and_config`)、卸载 (`uninstall_only`) 或环境配置 (`config_only`) 任务。
- **🤖 多 Agent 协同架构**：
  - **🧠 OrchestratorAgent (主管)**：负责意图解析、任务编排与全局记忆管理。
  - **🛠️ InstallerAgent (装包)**：负责寻找直链、下载、绕过防爬虫、UAC 提权静默安装以及基于 Winget/npm 的静默卸载。
  - **⚙️ EnvConfigAgent (环境)**：负责本地注册表扫描与 `PATH` 环境变量的无缝注入，并全局广播 `WM_SETTINGCHANGE` 使其即时生效。
  - **🕵️ CheckerAgent (审查)**：基于 LLM 动态生成的 `verify_cmd` 机制进行安装前的依赖预检与安装后的多维度闭环验证。
- **🧠 记忆系统 (Memory System)**：内置短期记忆与长期记忆（持久化为 JSONL），自动学习并记录用户的偏好与历史安装经验，在后续会话中动态注入上下文。
- **🔄 动态错误重试闭环**：基于 RAG 搜索增强与大模型动态规划，安装失败时可自动进行搜索重试或候选包名替换。
- **⚡ 无感静默安装与即时生效**：支持自动推断静默参数与 UAC 穿透提权，配置环境变量后无需重启电脑或终端即可生效。

### 🚀 安装与使用

1. **克隆项目**
   ```bash
   git clone <repository_url>
   cd installagent
   ```

2. **安装依赖**
   ```bash
   pip install -r requirements.txt
   ```

3. **环境配置**
   复制 `.env.example` 为 `.env`，并配置你的 LLM API Key（目前默认接入 MiniMax 的 Anthropic 兼容 API）：
   ```env
   MINIMAX_API_KEY=your_api_key_here
   MINIMAX_MODEL=abab6.5s-chat
   ```

4. **运行**
   ```bash
   # 交互模式
   python main.py
   
   # 单次命令模式
   python main.py "帮我装个 Node.js"
   ```

### 📦 打包为 EXE
项目已配置 PyInstaller，支持将核心逻辑打包为单文件独立可执行程序：
```bash
pyinstaller InstallAgent.spec
```
生成的 `InstallAgent.exe` 即可在其他 Windows 机器上免 Python 环境直接运行。

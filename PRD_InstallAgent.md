# 产品需求文档 (PRD)：智能应用安装与配置 Agent

## 1. 产品概述

### 1.1 产品背景

在 Windows 环境下，开发人员和普通用户经常需要安装各种软件并配置环境变量。传统的安装流程繁琐（搜索官网 -> 下载 -> 寻找安装路径 -> 点击安装 -> 手动配置系统环境变量 -> 重启终端），且常常因为缺失前置依赖（如缺失特定版本的 Node.js/Python）导致安装失败或运行报错。
为了解决这一痛点，我们计划开发一款**基于大语言模型 (LLM) 和多 Agent 协同架构的智能安装助手**。

### 1.2 产品愿景

打造一款“一句话完成环境配置”的超级助理。用户只需输入自然语言（例如：“帮我装个 Python 并配好环境”，或“我有个装好的 Git，帮我配下环境变量”），Agent 即可全自动完成意图解析、依赖检查、下载、提权安装以及注册表修改，让环境配置变得无感且绝对可靠。

***

## 2. 核心架构设计：主从协同 (Orchestrator-Workers) 模式

本系统抛弃了传统的单体巨石架构，采用**多 Agent 协同**的先进设计，包含 1 个主管大脑和 2 个专职干员：

- **🧠 主管 Agent (`OrchestratorAgent`)**：系统大脑。负责接收用户指令，调用 LLM 解析意图，查阅依赖知识库，并根据环境现状动态编排任务路由。
- **🛠️ 装包 Agent (`InstallerAgent`)**：底层执行者 1。专门对抗复杂的网络和安装包机制，负责寻找直链、下载文件、绕过防爬虫、识别包类型（msi/exe）并触发 UAC 提权进行静默安装。
- **⚙️ 环境 Agent (`EnvConfigAgent`)**：底层执行者 2。专门对抗 Windows 系统配置。负责在本地注册表中搜寻已安装软件的路径，修改系统 `PATH` 环境变量，并广播 `WM_SETTINGCHANGE` 使得配置即时生效。
- **🕵️ 审查 Agent (`CheckerAgent`)**：系统侦探。负责在安装前隐蔽执行本地命令（如 `node -v`），检查前置依赖是否满足要求。

***

## 3. 核心功能需求

### 3.1 自然语言意图解析 (NLU)

- **需求描述**：系统必须能听懂人类的模糊口语。
- **功能细节**：
  - 接入大语言模型（如 GPT-4 / Claude / 开源模型）。
  - 将口语（如“帮我配个 React 环境”）转化为结构化的 JSON 任务单，包含 `action` (动作类型)、`app_name` (标准包名)、`env_path` (可选路径)。
  - 支持四种动作识别：
    - `install_and_config`: 安装并配置环境。
    - `install_only`: 仅安装。
    - `config_only`: 软件已在本地，仅需寻找路径并配置环境。
    - `uninstall_only`: 仅卸载指定的软件。

### 3.2 智能依赖与前置条件排查 (Dependency Resolution)

- **需求描述**：安装主软件前，必须确保系统环境符合其运行要求。
- **功能细节**：
  - **四级 Fallback 依赖获取策略**：
    1. **最高优**：本地硬编码字典覆盖（用于特殊业务规则）。
    2. **第一梯队**：调用 Windows 官方包管理器 `Winget` 解析清单中的 `Dependencies` 字段。
    3. **第二梯队**：如果 Winget 未收录，请求大模型利用先验知识推断依赖。
    4. **兜底方案**：调用搜索引擎抓取软件官网的“系统要求”页面。
  - **动态干预机制**：若发现本地缺失依赖或版本过低，主管 Agent 必须有能力**打断主线任务**，临时调度装包 Agent 补齐依赖后，再恢复主线任务。

### 3.3 无感静默安装与提权 (UAC & Silent Install)

- **需求描述**：下载完成后，用户无需点击“下一步”。
- **功能细节**：
  - 智能推断静默参数（`.msi` 对应 `/qn`，常规 `.exe` 对应 `/S` 或 `/VERYSILENT`）。
  - **UAC 穿透**：通过 Windows 底层 `ctypes.windll.shell32.ShellExecuteW` API，在非管理员进程中主动拉起 UAC 授权弹窗，确保静默安装不会因权限不足而崩溃。

### 3.4 环境变量即时生效配置 (Env Configuration)

- **需求描述**：告别“配置环境变量后需重启电脑/重启终端”的旧时代。
- **功能细节**：
  - **本地雷达**：对于已安装但未配环境的软件，遍历 `HKEY_LOCAL_MACHINE` 和 `HKEY_CURRENT_USER` 的 `Uninstall` 注册表节点，自动提取 `InstallLocation`。
  - **无缝注入**：操作注册表将路径追加至 `HKEY_CURRENT_USER\Environment\Path`，并自动处理去重。
  - **全局广播**：调用 `SendMessageTimeoutW` 向 Windows 系统广播 `WM_SETTINGCHANGE` 消息，使所有新开启的进程立即感知最新的环境变量。

### 3.5 任务结果的闭环验证机制 (Verification System)

- **需求描述**：执行命令不等于执行成功，系统必须具备多维度的结果验证能力，拒绝“盲目自信”。
- **功能细节**：
  - **安装成功验证**：
    1. 进程级：安装程序的退出码 (Exit Code) 为 0。
    2. 注册表级：`LocalAppFinder` 能在 `Uninstall` 节点扫描到该软件的新增记录及 `InstallLocation`。
    3. 命令级：`CheckerAgent` 能够成功执行该软件的探针命令（如 `app --version`）。
  - **卸载成功验证**：
    1. 注册表级（核心）：卸载命令执行后，该软件的注册表 `Uninstall` 节点记录彻底消失。
    2. 文件级：核心安装目录的可执行文件已被移除。
  - **环境变量生效验证**：
    1. 回读验证：重读注册表 `Environment\Path` 确认路径已写入。
    2. 进程验证：启动一个全新的子进程（模拟新终端），执行 `where <command>`，若能返回刚刚配置的路径，则证明全局广播生效。

***

## 4. 核心业务流程图 (User Journey)

系统已升级为**基于混合路由（Hybrid Router）与 RAG 增强的大模型动态步骤重试闭环**流程。以用户输入 **“帮我装个 mysql”** 为例，系统流转如下：

1.  **用户输入** -> `OrchestratorAgent` 接收指令。
2.  **上下文预检索 (RAG 增强)** -> `SearchAgent` 在后台尝试使用 Winget 检索 `mysql` 的官方安装清单，若检索到详细的下载直链与静默参数，则作为上下文（External Context）保存。
3.  **LLM 意图与步骤规划** -> `LLMParser` 解析指令，**并结合传入的检索上下文**，生成准确无幻觉的**操作步骤数组 (steps)**（如：第一步下载检索到的直链，第二步执行静默安装）。
4.  **Agent 依步骤执行** -> `OrchestratorAgent` 按序将步骤分发给底层的专职 Agent（如 `InstallerAgent`）进行物理执行。
5.  **操作结果检查** -> 每一步执行完毕后，调用验证探针检查是否真实成功。
6.  **失败反馈与深度搜索重规划 (Retry Loop)** -> 
    *   *分支 A (成功)*：继续执行下一步，直到所有步骤完成。
    *   *分支 B (失败)*：如果之前的预检索未覆盖当前错误，`SearchAgent` 将进行二次深度搜索。将当前步骤的**失败原因**以及**新检索到的文档**一并作为新的上下文反馈给大模型。大模型根据真实资料重新思考，生成补救操作步骤，系统回到第 4 步继续执行。
7.  **任务结束** -> 所有步骤均成功，或达到最大重试次数上限后退出，向用户汇报最终结果。

***

## 5. 非功能性需求 (NFR)

- **兼容性**：核心代码基于 Python 3.x 编写，仅限 Windows 10/11 操作系统运行。
- **安全性**：尽量修改**用户级 (User)** 环境变量而非系统级，将风险降至最低。UAC 提权必须通过系统原生弹窗由用户最终确认，严禁利用系统漏洞绕过 UAC。
- **可扩展性**：采用多 Agent 架构，未来如需增加卸载功能，只需新增 `UninstallerAgent` 并在主管处增加路由即可。

***

## 6. 工业化改造进展（P1-PR01）

### 6.1 本次已完成

- `LocalCommandExecutor` 新增结构化执行结果模型 `CommandResult`，用于统一返回成功状态、标准输出、错误输出和退出码。
- 命令执行链路移除 `node -v` 的模拟返回逻辑，恢复真实环境检测行为。
- 命令执行改为参数化调用，不再使用 `shell=True` 模式，降低命令注入风险。
- 兼容保留 `run_command_and_get_output`，内部复用结构化执行能力，保证上层模块可渐进升级。
- 新增命令执行器回归测试，覆盖成功、失败、字符串命令拆分与旧接口兼容场景。

### 6.2 本次仍未完成

- `CheckerAgent` 尚未全面切换到结构化结果模型。
- `InstallerAgent` 真实安装执行与完整闭环验证仍需在后续 PR 完成。
- 全局错误码体系和统一日志模型仍待建立。

### 6.3 增量进展（P1-PR02）

- `CheckerAgent.check_dependency` 已切换为结构化结果 `DependencyCheckResult`，新增 `code` 字段用于稳定机读判断。
- `OrchestratorAgent` 已改为消费结构化依赖检查结果，并输出包含错误码的审查日志。
- `verify_env_effective` 增加可选 `expected_path` 校验能力，避免仅凭 `where` 有输出就误判成功。
- 新增审查 Agent 回归测试，覆盖依赖满足、版本过低、未知依赖策略、预期路径不匹配场景。

### 6.4 当前待办

- `InstallerAgent` 仍未完成真实安装执行闭环（下载、执行、退出码与注册表验证统一输出）。
- 统一错误码规范需扩展到 `InstallerAgent` 与 `EnvConfigAgent`。
- 结构化日志与任务级 `task_id` 追踪仍待实施。

### 6.5 增量进展（P1-PR03）

- `InstallerAgent.execute` 已接入真实下载流程，新增下载结果校验（文件存在与文件大小）并输出标准错误码。
- `UACInstaller.install` 已切换为结构化结果 `InstallExecutionResult`，统一返回安装阶段成功状态、退出码与错误信息。
- 安装链路新增执行失败、验证失败、验证成功三类稳定返回码，避免“执行过即算成功”的误判。
- 新增装包 Agent 回归测试，覆盖安装包缺失、执行失败、验证失败、执行成功四类场景。
- 同步修复命令执行器 `STARTUPINFO` 调用方式，确保真实命令执行链路可用。

### 6.6 当前待办

- 统一错误码规范需继续扩展到 `EnvConfigAgent`。
- 结构化日志与任务级 `task_id` 追踪仍待实施。
- 下载文件签名校验与哈希校验尚未纳入安装流程。

### 6.7 增量进展（P1-PR04）

- `EnvConfigAgent.execute` 已补齐标准错误码输出：路径缺失、注册表写入失败、生效验证失败、验证成功。
- `EnvConfigAgent` 增加 `task_id` 透传能力，并在日志前缀中统一输出任务标识。
- `OrchestratorAgent` 已引入任务级 `task_id` 生成与日志追踪，并将同一 `task_id` 传递到安装与环境子流程。
- `InstallerAgent` 已支持 `task_id` 日志透传，便于跨模块追踪同一任务。
- 新增环境 Agent 与主管 Agent 回归测试，覆盖错误码分支与任务ID透传行为。

### 6.8 当前待办

- 结构化日志尚为文本前缀形式，需演进为统一 JSON 日志模型。
- 下载文件签名校验与哈希校验尚未纳入安装流程。
- 统一错误码字典需抽离为共享常量，避免模块内硬编码分散维护。

### 6.9 增量进展（P1-PR05）

- 新增 `tools/runtime_standards.py`，集中维护跨模块错误码常量与统一消息构建方法。
- `OrchestratorAgent`、`InstallerAgent`、`EnvConfigAgent`、`CheckerAgent` 已接入 JSON 结构化日志输出，支持 `task_id` 贯穿追踪。
- `InstallerAgent` 与 `EnvConfigAgent` 已改为基于共享错误码常量构建返回消息，减少模块内硬编码分散问题。
- 新增运行时标准工具回归测试，覆盖错误码消息格式与 JSON 日志可解析性。

### 6.10 当前待办

- 下载文件签名校验与哈希校验尚未纳入安装流程。
- 结构化日志尚未接入外部持久化与检索链路（当前为标准输出）。
- 任务执行结果模型仍以元组返回，后续可升级为统一数据类输出。

### 6.11 增量进展（P1-PR06）

- `InstallerAgent` 新增安装包 SHA256 校验流程，并在执行安装前完成校验闸门控制。
- 新增哈希相关错误码：`INSTALLER_HASH_MISSING`、`INSTALLER_HASH_MISMATCH`、`INSTALLER_HASH_COMPUTE_FAILED`。
- `PackageLocator` 本地清单新增 `hash_required` 策略位，为后续逐步强制校验提供配置基础。
- 新增哈希校验相关回归测试，覆盖安装流程哈希失败中断与 SHA256 校验成功分支。

### 6.12 当前待办

- 下载文件签名校验尚未纳入安装流程。
- 结构化日志尚未接入外部持久化与检索链路（当前为标准输出）。
- 任务执行结果模型仍以元组返回，后续可升级为统一数据类输出。

### 6.13 增量进展（P1-PR07）

- `InstallerAgent` 新增 Authenticode 签名校验流程，支持按策略位 `signature_required` 启用强校验。
- 新增签名相关错误码：`INSTALLER_SIGNATURE_MISSING_POLICY`、`INSTALLER_SIGNATURE_UNTRUSTED`、`INSTALLER_SIGNATURE_CHECK_FAILED`。
- 安装流程在哈希校验后增加签名校验闸门，签名失败将阻断安装执行。
- 新增签名校验回归测试，覆盖签名不可信中断与签名有效通过分支。

### 6.14 当前待办

- 结构化日志尚未接入外部持久化与检索链路（当前为标准输出）。
- 任务执行结果模型仍以元组返回，后续可升级为统一数据类输出。
- 哈希与签名策略仍为本地清单内字段，后续需接入统一配置中心。

### 6.15 增量进展（P1-PR08）

- `runtime_standards.log_event` 新增 JSONL 落盘能力，默认写入 `logs/runtime_events.jsonl`。
- 新增 `read_events_by_task_id` 检索函数，支持按任务ID回溯结构化日志事件链。
- `log_event` 增加可选 `log_file_path` 参数，便于测试与后续接入外部日志路径。
- 新增日志持久化与按任务检索回归测试，验证落盘与过滤逻辑可用。

### 6.16 当前待办

- 任务执行结果模型仍以元组返回，后续可升级为统一数据类输出。
- 哈希与签名策略仍为本地清单内字段，后续需接入统一配置中心。
- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。

### 6.17 增量进展（P1-PR09）

- 新增统一执行结果模型 `AgentExecutionResult`，包含 `ok`、`code`、`message` 与可选扩展字段。
- `InstallerAgent` 与 `EnvConfigAgent` 已从元组返回升级为 `AgentExecutionResult` 返回。
- `OrchestratorAgent` 已完成新模型适配，任务路由与终态日志统一消费结果模型。
- 测试用例已适配新结果模型断言，并新增 `AgentExecutionResult.to_message` 行为测试。

### 6.18 当前待办

- 哈希与签名策略仍为本地清单内字段，后续需接入统一配置中心。
- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- `CheckerAgent` 的安装与环境验证仍以布尔返回，后续可进一步统一到结果模型。

### 6.19 增量进展（P1-PR10）

- `CheckerAgent.verify_installation` 与 `CheckerAgent.verify_env_effective` 已升级为 `AgentExecutionResult` 返回。
- 新增审查类错误码：`CHECK_INSTALLATION_VERIFIED`、`CHECK_INSTALLATION_NOT_FOUND`、`CHECK_ENV_VERIFIED`、`CHECK_ENV_FAILED`、`CHECK_ENV_PATH_MISMATCH`。
- `InstallerAgent` 与 `EnvConfigAgent` 已适配消费审查结果模型，不再依赖布尔返回。
- 相关回归测试已同步适配，验证安装与环境链路在新模型下可稳定运行。

### 6.20 当前待办

- 哈希与签名策略仍为本地清单内字段，后续需接入统一配置中心。
- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。

### 6.21 增量进展（P1-PR11）

- 新增 `config/install_policies.json` 作为安装策略中心配置文件，承载 `hash_required` 与 `signature_required` 等策略项。
- 新增 `InstallPolicyStore`，提供策略文件读取与按应用查询能力。
- `PackageLocator` 已接入策略覆盖逻辑，安装包定位结果会统一合并策略配置。
- 新增策略配置回归测试，覆盖策略读取与定位结果覆盖行为。

### 6.22 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心目前为本地 JSON 文件，后续可升级为远程配置中心与版本控制机制。

### 6.23 增量进展（P1-PR12）

- `InstallPolicyStore` 新增分环境策略读取能力，支持 `default_policy` + `environments.<env>.apps` 分层合并。
- 策略中心新增灰度控制能力，支持 `rollout_percent` 按一致性哈希做应用级策略放量。
- `install_policies.json` 已升级为版本化结构，包含全局默认策略、环境默认策略和应用策略配置。
- 新增策略回归测试覆盖：版本化策略读取、环境策略覆盖、灰度比例为 0 的拦截行为。

### 6.24 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心仍为本地文件，后续需接入远程配置、签名校验与版本回滚机制。

### 6.25 增量进展（P1-PR13）

- `InstallPolicyStore` 新增远程策略拉取能力，支持通过 `INSTALLAGENT_POLICY_URL` 或构造参数配置远程策略源。
- 新增远程策略完整性校验能力，支持 `expected_sha256` 校验，不匹配时自动回退本地策略文件。
- 远程策略拉取失败、解析异常或校验失败场景均已实现本地回退，保证策略读取可用性。
- 新增回归测试覆盖远程优先读取与哈希不匹配回退行为。

### 6.26 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心需继续补齐远程策略签名校验、版本回滚和发布审计机制。

### 6.27 增量进展（P1-PR14）

- `InstallPolicyStore` 新增远程策略签名校验能力，支持基于 HMAC-SHA256 的 `expected_signature + signature_key` 校验。
- 新增远程策略版本回退保护：默认拒绝低于本地/备份版本的远程策略，避免误回滚覆盖。
- 新增最后一次有效策略备份机制，远程和本地策略均不可用时可从备份回退加载。
- 新增回归测试覆盖：远程签名校验通过、远程版本回退保护生效场景。

### 6.28 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心需继续补齐远程发布审计、审批流与自动回滚策略。

### 6.29 增量进展（P1-PR15）

- `InstallPolicyStore` 新增远程策略审批门禁能力，支持 `require_remote_approval` 和元数据审批校验。
- 新增策略加载审计日志机制，记录远程接受、拒绝、失败、回退和备份保存事件。
- 审批未通过的远程策略将被拒绝并回退本地/备份策略，避免未授权配置生效。
- 新增回归测试覆盖审批门禁拒绝和审计日志写入行为。

### 6.30 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心需补齐远程发布审批链路与自动回滚触发策略（按失败率/错误码）。

### 6.31 增量进展（P1-PR16）

- 审批门禁新增审批追踪ID要求：远程策略需提供 `metadata.approval_id` 才可通过审批校验。
- 审计日志新增 `approval_id` 透传，远程策略接受事件可关联审批单号。
- `InstallPolicyStore` 新增审计检索能力，支持按 `event` 与 `approval_id` 过滤读取。
- 新增回归测试覆盖审批追踪ID写入与按审批ID检索审计日志行为。

### 6.32 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- 策略中心需补齐远程发布审批链路闭环（审批系统对接）与自动回滚触发策略（按失败率/错误码）。

### 6.33 增量进展（P1-PR17）

- `LLMParser` 已接入 MiniMax 文本对话接口，支持通过环境变量配置 `MINIMAX_API_KEY`、`MINIMAX_MODEL`、`MINIMAX_API_URL`。
- 新增云端解析与本地规则双轨机制：云端解析失败、返回异常或未配置密钥时自动回退本地规则。
- 新增模型输出 JSON 提取能力，支持从纯 JSON 或包裹文本中抽取结构化任务对象。
- 新增解析器回归测试，覆盖云端成功解析、云端异常回退、无密钥回退场景。

### 6.34 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- LLM 接入仍缺少请求重试、熔断与模型多提供方切换机制。

### 6.35 增量进展（P1-PR18）

- `main.py` 已支持命令行自然语言指令输入，允许通过 `python main.py <自然语言指令>` 直接触发任务。
- 新增交互式命令行模式，启动后可连续输入自然语言指令并实时编排执行。
- 交互模式支持 `exit`、`quit`、`q`、`退出` 退出指令，支持 `Ctrl+C`/`Ctrl+D` 安全退出。
- 移除固定演示场景硬编码，入口行为改为“参数优先、交互兜底”。

### 6.36 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- LLM 接入仍缺少请求重试、熔断与模型多提供方切换机制。

### 6.37 增量进展（P1-PR19）

- `InstallerAgent` 新增“包定位失败后的回退安装策略”，可按应用名触发包管理器安装路径。
- `openclaw` 场景新增 npm 全局安装回退：当下载链接缺失时执行 `npm install -g openclaw@latest` 并进行命令可用性验证。
- 新增错误码：`INSTALLER_PACKAGE_MANAGER_FAILED`、`INSTALLER_PACKAGE_MANAGER_VERIFY_FAILED`，明确区分回退安装与回退验证失败。
- 新增回归测试覆盖 OpenClaw 回退安装成功和回退验证失败两类场景。

### 6.38 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多 Agent 返回结果模型可继续扩展统一 `details` 字段规范与错误码分层文档。
- LLM 接入仍缺少请求重试、熔断与模型多提供方切换机制。

### 6.39 增量进展（P1-PR20）

- `InstallerAgent` 新增安装失败智能重试链路：主安装包定位失败或安装执行失败后，自动触发 LLM 候选包名重试与搜索能力重试。
- `OrchestratorAgent` 已将 `LLMParser` 注入 `InstallerAgent`，实现同一任务内的 LLM 二次解析与安装重试闭环。
- `PackageLocator` 新增 `search_package_info`，支持别名归一化与二次 Winget 检索，作为安装失败后的搜索能力兜底。
- 失败链路输出增强：当包管理器回退、LLM 重试、搜索重试均失败时，统一在返回消息中汇总失败原因，便于定位问题。
- 新增与扩展测试覆盖：补充装包 Agent 单元测试与主管编排集成测试，重点覆盖“LLM调起”“安装失败后重试”“失败原因输出”。

### 6.41 增量进展（P1-PR21）

- `LLMParser` 已从原生的 OpenAI 风格接口升级接入 MiniMax 的 Anthropic 兼容 API（`text-anthropic-api`）。
- 调整了 `MINIMAX_API_URL` 默认端点至 `https://api.minimaxi.com/anthropic/v1/messages`。
- 修改了网络请求体的格式，使用 `x-api-key` 和 `anthropic-version` 请求头，并调整了结果的解析逻辑适配 Anthropic 格式。
- 新增 `llm_api_response` 结构化日志事件，详细记录模型原始返回 `raw_content` 和解析后的结构化字典 `parsed_json`，方便对会话结果进行完整链路溯源。
- 同步修正了相关的单测 Mock 数据结构，全部测试用例验证通过。

### 6.42 增量进展（P1-PR22）

- `LLMParser` 增加了对 `uninstall_only` 动作的支持，现在大模型能够识别用户的卸载意图。
- `InstallerAgent` 新增 `uninstall` 方法，支持通过 Winget 或特定包管理器（如 npm）进行软件的静默卸载。
- `OrchestratorAgent` 在执行编排中引入了对 `uninstall_only` 的短路处理逻辑，同时兼容大模型规划的卸载步骤执行。

### 6.43 当前待办

- 结构化日志当前为本地文件持久化，后续需接入集中检索与告警平台。
- 多提供方模型切换机制。
- 环境配置的自动回滚机制（在卸载软件时同步清理注册表和 PATH）。

### 6.44 增量进展（P1-PR23）

- 引入本地 `.env` 文件来安全管理 `MINIMAX_API_KEY` 等敏感环境变量，避免密钥硬编码或泄露。
- 初始化 Git 代码仓库，并在 `.gitignore` 中配置排除 `.env` 文件，实现密钥安全隔离。

---

## 7. Agent 记忆系统设计 (Agent Memory System Design)

为了让 Agent 在多次执行任务中能够累积经验并贴合用户习惯，系统新增了记忆系统设计。
详细的设计架构、接口设计以及存储模型请参考：
👉 [Agent_Memory_System_Design.md](docs/Agent_Memory_System_Design.md)

主要包括：
- **短期记忆 (Short-Term Memory)**：管理单次任务 (Task) 的上下文和中间状态。
- **长期记忆 (Long-Term Memory)**：持久化存储用户偏好 (Preferences) 与历史安装经验 (Episodic Memory)。
- 记忆的检索与巩固机制将深度整合至 `OrchestratorAgent` 与 `LLMParser` 中。

---
*文档版本: v1.23 | 更新日期: 2026-04-07*

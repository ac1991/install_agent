# InstallAgent 记忆系统 (Memory System) 设计方案

## 1. 设计背景与目标

目前 InstallAgent 的执行过程主要依赖静态的配置文件 (`install_policies.json`) 和大语言模型单次的推理能力（基于 RAG 检索上下文）。为了让 Agent 能够“越用越聪明”，在多次任务中累积经验，并贴合用户的个人习惯，我们需要引入一套**记忆系统 (Memory System)**。

**设计目标：**
1. **短期记忆 (Short-Term Memory)**：在单次安装任务（Task）中，共享上下文，避免多 Agent 之间传递冗余参数，并在重试链路 (Retry Loop) 中保持状态。
2. **长期记忆 (Long-Term Memory)**：
   - **用户偏好 (User Preferences)**：记录用户的使用习惯，如“偏好全局安装”、“总是安装到 D 盘”、“习惯用 npm 替代 yarn”。
   - **经验教训 (Episodic Memory)**：记录历史上成功的解决路径或失败的避坑指南。如：“上次安装 MySQL 失败是因为缺少 VC++，系统最终通过补齐依赖安装成功，下次直接先检查 VC++”。
   - **语义知识 (Semantic Memory)**：动态积累的包名映射（如 `node` -> `NodeJS`）或特定静默参数。

---

## 2. 记忆系统分层架构

记忆系统采用双层架构：
- **工作区记忆 (Working Memory / Short-Term)**：基于内存存储（Dict/Object），与 `task_id` 绑定，生命周期仅存在于单次运行。
- **持久化记忆 (Persistent Memory / Long-Term)**：基于本地 SQLite 数据库或 JSONL 文件存储，跨会话读取。考虑到当前系统追求极简打包 (PyInstaller)，初期可采用本地 SQLite 或结构化 JSON 存储。

---

## 3. 核心组件与接口设计 (Python 伪代码)

根据代码规范要求，类和方法必须使用中文注释描述作用。

```python
from typing import Any, Dict, List, Optional
from datetime import datetime
import json

class MemoryItem:
    """
    表示单条记忆的实体数据类。
    用于封装记忆的内容、类型以及时间戳等元数据。
    """
    def __init__(self, memory_id: str, memory_type: str, content: Dict[str, Any], task_id: Optional[str] = None):
        """
        初始化单条记忆对象。
        :param memory_id: 记忆的唯一标识 (UUID)
        :param memory_type: 记忆类型，如 "preference" (偏好), "experience" (经验), "context" (上下文)
        :param content: 记忆的具体内容，JSON 格式
        :param task_id: 关联的任务 ID（可选）
        """
        self.memory_id = memory_id
        self.memory_type = memory_type
        self.content = content
        self.task_id = task_id
        self.created_at = datetime.now()

class ShortTermMemory:
    """
    短期记忆管理器，负责维护单次任务 (Task) 的上下文状态。
    存在于内存中，任务结束后销毁或有选择地提炼为长期记忆。
    """
    def __init__(self, task_id: str):
        self.task_id = task_id
        self._context: Dict[str, Any] = {}

    def update_context(self, key: str, value: Any) -> None:
        """
        更新任务上下文中的指定键值对。
        :param key: 上下文键名，如 "download_path" 或 "retry_count"
        :param value: 上下文对应的值
        """
        self._context[key] = value

    def get_context(self, key: str) -> Any:
        """
        获取当前任务的上下文值。
        :param key: 上下文键名
        :return: 上下文值，如果不存在则返回 None
        """
        return self._context.get(key)

class LongTermMemory:
    """
    长期记忆管理器，负责持久化存储用户偏好与历史经验。
    基于本地文件或轻量级数据库实现。
    """
    def __init__(self, db_path: str = "logs/long_term_memory.jsonl"):
        """
        初始化长期记忆管理器。
        :param db_path: 持久化存储路径
        """
        self.db_path = db_path

    def add_experience(self, app_name: str, successful_steps: List[Dict[str, Any]]) -> None:
        """
        记录一次成功的安装经验，供未来参考。
        :param app_name: 软件名称，如 "mysql"
        :param successful_steps: 导致成功的步骤列表
        """
        # 将成功经验持久化到本地存储
        pass

    def get_preferences(self) -> Dict[str, Any]:
        """
        获取所有的用户偏好设置。
        :return: 用户偏好字典，如 {"default_install_drive": "D:", "npm_global": True}
        """
        # 从本地读取偏好
        return {}

    def retrieve_experience(self, app_name: str) -> Optional[Dict[str, Any]]:
        """
        检索特定软件的历史安装经验。
        :param app_name: 软件名称
        :return: 历史经验数据，如果没有则返回 None
        """
        # 检索并返回相关经验
        return None

class MemoryManager:
    """
    全局记忆调度中心，统筹短期和长期记忆的访问。
    作为 OrchestratorAgent 的属性被注入使用。
    """
    def __init__(self, task_id: str):
        """
        初始化记忆管理器，绑定当前任务。
        :param task_id: 当前任务的唯一标识
        """
        self.short_term = ShortTermMemory(task_id)
        self.long_term = LongTermMemory()

    def consolidate_memory(self) -> None:
        """
        记忆巩固：在任务结束时被调用。
        负责评估短期记忆中的上下文，将有价值的信息（如用户纠正的操作、重试成功的路径）
        转化为长期记忆（经验或偏好）并持久化。
        """
        pass
```

---

## 4. 记忆系统在现有流程中的整合 (Integration Workflow)

1. **指令接收阶段 (`OrchestratorAgent`)**：
   - 当接收到用户输入 `"帮我装个 mysql"`。
   - `OrchestratorAgent` 调用 `MemoryManager.long_term.retrieve_experience("mysql")` 检索是否曾经有失败及成功的经验。
   - 调用 `MemoryManager.long_term.get_preferences()` 获取如“默认安装盘符”的偏好。
   - 将上述记忆作为 **System Context** 注入给 `LLMParser`，提升生成的准确率。

2. **执行与重试阶段 (`InstallerAgent` & `SearchAgent`)**：
   - 每次执行步骤的中间状态（如已下载的临时路径、解压后的目录）写入 `MemoryManager.short_term`，避免步骤间通过参数透传。
   - 若安装失败，将错误原因写入短期记忆。`LLMParser` 二次规划时，读取短期记忆中的历史错误，避免重复相同的错误操作。

3. **任务收尾阶段 (Consolidation)**：
   - 任务全部成功后，`OrchestratorAgent` 触发 `MemoryManager.consolidate_memory()`。
   - 将本次经过重试后最终成功的步骤，固化为长期经验记忆；如果用户通过自然语言指出了“以后都给我装到 D 盘”，则将其提炼并更新至用户偏好记忆。

---

## 5. 存储模型设计 (JSONL 示例)

在 `logs/long_term_memory.jsonl` 中的数据结构示例：

```json
{"memory_id": "mem-001", "memory_type": "preference", "key": "default_drive", "value": "D:", "updated_at": "2026-03-24T10:00:00"}
{"memory_id": "mem-002", "memory_type": "experience", "app_name": "mysql", "success_strategy": {"required_deps": ["vcredist_x64"], "silent_args": "/S /v/qn"}, "updated_at": "2026-03-24T10:05:00"}
```

## 6. 下一步演进计划

1. **P1-PR23**: 实现 `MemoryItem`、`ShortTermMemory`、`LongTermMemory` 基础类，并接入 `OrchestratorAgent`。
2. **P1-PR24**: 修改 `LLMParser` 的 Prompt 组装逻辑，支持注入长期记忆（经验与偏好）。
3. **P1-PR25**: 实现任务结束时的“记忆巩固 (Consolidation)”逻辑，将成功的重试路径固化为经验记忆。

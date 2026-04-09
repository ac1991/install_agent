import json
import os
import uuid
from typing import Any, Dict, List, Optional
from datetime import datetime

class MemoryItem:
    """
    表示单条记忆的实体数据类。
    用于封装记忆的内容、类型以及时间戳等元数据。
    """
    def __init__(self, memory_id: str, memory_type: str, content: Dict[str, Any], task_id: Optional[str] = None, created_at: Optional[str] = None):
        """
        初始化单条记忆对象。
        :param memory_id: 记忆的唯一标识 (UUID)
        :param memory_type: 记忆类型，如 "preference" (偏好), "experience" (经验), "context" (上下文)
        :param content: 记忆的具体内容，JSON 格式
        :param task_id: 关联的任务 ID（可选）
        :param created_at: 创建时间字符串（可选）
        """
        self.memory_id = memory_id
        self.memory_type = memory_type
        self.content = content
        self.task_id = task_id
        self.created_at = created_at or datetime.now().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        """将记忆对象转换为字典，方便序列化为 JSON"""
        return {
            "memory_id": self.memory_id,
            "memory_type": self.memory_type,
            "content": self.content,
            "task_id": self.task_id,
            "created_at": self.created_at
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryItem":
        """从字典中恢复为 MemoryItem 对象"""
        return cls(
            memory_id=data.get("memory_id", str(uuid.uuid4())),
            memory_type=data.get("memory_type", "unknown"),
            content=data.get("content", {}),
            task_id=data.get("task_id"),
            created_at=data.get("created_at")
        )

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
        
    def get_all(self) -> Dict[str, Any]:
        """
        获取所有短期上下文。
        :return: 上下文字典
        """
        return self._context

class LongTermMemory:
    """
    长期记忆管理器，负责持久化存储用户偏好与历史经验。
    基于本地 JSONL 文件实现。
    """
    def __init__(self, db_path: str = "logs/long_term_memory.jsonl"):
        """
        初始化长期记忆管理器。
        :param db_path: 持久化存储路径
        """
        self.db_path = db_path
        # 确保日志目录存在
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)

    def _read_all(self) -> List[MemoryItem]:
        """内部方法：读取所有的持久化记忆"""
        items = []
        if not os.path.exists(self.db_path):
            return items
        with open(self.db_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        data = json.loads(line)
                        items.append(MemoryItem.from_dict(data))
                    except json.JSONDecodeError:
                        continue
        return items

    def _append_memory(self, memory_item: MemoryItem) -> None:
        """内部方法：将单条记忆追加到文件"""
        with open(self.db_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(memory_item.to_dict(), ensure_ascii=False) + "\n")

    def add_experience(self, app_name: str, successful_steps: List[Dict[str, Any]], task_id: Optional[str] = None) -> None:
        """
        记录一次成功的安装经验，供未来参考。
        :param app_name: 软件名称，如 "mysql"
        :param successful_steps: 导致成功的步骤列表
        :param task_id: 关联任务ID
        """
        content = {
            "app_name": app_name.lower(),
            "successful_steps": successful_steps
        }
        item = MemoryItem(
            memory_id=str(uuid.uuid4()),
            memory_type="experience",
            content=content,
            task_id=task_id
        )
        self._append_memory(item)

    def get_preferences(self) -> Dict[str, Any]:
        """
        获取所有的用户偏好设置。
        :return: 用户偏好字典
        """
        items = self._read_all()
        prefs = {}
        for item in items:
            if item.memory_type == "preference":
                # 合并偏好，后出现的覆盖先出现的
                prefs.update(item.content)
        return prefs

    def retrieve_experience(self, app_name: str) -> Optional[Dict[str, Any]]:
        """
        检索特定软件的历史安装经验。
        :param app_name: 软件名称
        :return: 历史经验数据，如果没有则返回 None
        """
        items = self._read_all()
        # 获取最新的一条经验
        app_name_lower = app_name.lower()
        latest_experience = None
        for item in items:
            if item.memory_type == "experience" and item.content.get("app_name") == app_name_lower:
                latest_experience = item.content
        return latest_experience

class MemoryManager:
    """
    全局记忆调度中心，统筹短期和长期记忆的访问。
    作为 OrchestratorAgent 的属性被注入使用。
    """
    def __init__(self, task_id: str, db_path: str = "logs/long_term_memory.jsonl"):
        """
        初始化记忆管理器，绑定当前任务。
        :param task_id: 当前任务的唯一标识
        :param db_path: 长期记忆存储路径
        """
        self.short_term = ShortTermMemory(task_id)
        self.long_term = LongTermMemory(db_path=db_path)

    def consolidate_memory(self, app_name: str, successful_steps: List[Dict[str, Any]]) -> None:
        """
        记忆巩固：在任务结束时被调用。
        负责评估短期记忆中的上下文，将有价值的信息（如用户纠正的操作、重试成功的路径）
        转化为长期记忆（经验或偏好）并持久化。
        :param app_name: 安装的软件名
        :param successful_steps: 最终执行成功的步骤列表
        """
        if not app_name or not successful_steps:
            return
            
        # 如果经历了重试并且最终成功，或者本身就是一次成功的复杂步骤，将其固化为经验
        self.long_term.add_experience(
            app_name=app_name,
            successful_steps=successful_steps,
            task_id=self.short_term.task_id
        )

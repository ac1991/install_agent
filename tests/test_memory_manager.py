import os
import json
import uuid
import pytest
from tools.memory_manager import MemoryItem, ShortTermMemory, LongTermMemory, MemoryManager

@pytest.fixture
def temp_db_path(tmp_path):
    """提供一个临时的日志文件路径用于测试"""
    return os.path.join(tmp_path, "test_long_term_memory.jsonl")

def test_memory_item_serialization():
    """测试 MemoryItem 的序列化和反序列化"""
    item = MemoryItem(
        memory_id="test-123",
        memory_type="preference",
        content={"theme": "dark"},
        task_id="task-1"
    )
    data = item.to_dict()
    assert data["memory_id"] == "test-123"
    assert data["content"]["theme"] == "dark"
    
    recovered = MemoryItem.from_dict(data)
    assert recovered.memory_id == "test-123"
    assert recovered.content["theme"] == "dark"

def test_short_term_memory():
    """测试短期记忆更新和获取"""
    stm = ShortTermMemory("task-123")
    stm.update_context("download_url", "http://example.com/file.exe")
    stm.update_context("retry_count", 2)
    
    assert stm.get_context("download_url") == "http://example.com/file.exe"
    assert stm.get_context("retry_count") == 2
    assert stm.get_context("not_exist") is None
    
    all_ctx = stm.get_all()
    assert "download_url" in all_ctx
    assert len(all_ctx) == 2

def test_long_term_memory_experience(temp_db_path):
    """测试长期记忆经验的写入和检索"""
    ltm = LongTermMemory(db_path=temp_db_path)
    
    # 刚开始应该为空
    exp = ltm.retrieve_experience("mysql")
    assert exp is None
    
    # 写入一条经验
    steps = [{"agent": "InstallerAgent", "command_or_action": "mysql-installer.exe /S"}]
    ltm.add_experience("MySQL", steps, "task-1")
    
    # 应该能检索到（忽略大小写）
    exp2 = ltm.retrieve_experience("mysql")
    assert exp2 is not None
    assert exp2["app_name"] == "mysql"
    assert exp2["successful_steps"][0]["agent"] == "InstallerAgent"

def test_long_term_memory_preferences(temp_db_path):
    """测试长期记忆偏好的写入和检索"""
    ltm = LongTermMemory(db_path=temp_db_path)
    
    # 手动写入偏好项
    pref1 = MemoryItem(str(uuid.uuid4()), "preference", {"install_drive": "D:"})
    pref2 = MemoryItem(str(uuid.uuid4()), "preference", {"npm_global": True})
    ltm._append_memory(pref1)
    ltm._append_memory(pref2)
    
    prefs = ltm.get_preferences()
    assert prefs["install_drive"] == "D:"
    assert prefs["npm_global"] is True
    
    # 测试覆盖
    pref3 = MemoryItem(str(uuid.uuid4()), "preference", {"install_drive": "E:"})
    ltm._append_memory(pref3)
    prefs_updated = ltm.get_preferences()
    assert prefs_updated["install_drive"] == "E:"

def test_memory_manager_consolidation(temp_db_path):
    """测试全局记忆管理器的巩固逻辑"""
    manager = MemoryManager("task-123", db_path=temp_db_path)
    
    # 更新短期上下文
    manager.short_term.update_context("test_key", "test_val")
    
    # 触发巩固
    steps = [{"agent": "EnvConfigAgent", "command_or_action": "add path"}]
    manager.consolidate_memory("Git", steps)
    
    # 验证是否写入长期记忆
    exp = manager.long_term.retrieve_experience("git")
    assert exp is not None
    assert exp["app_name"] == "git"
    assert len(exp["successful_steps"]) == 1

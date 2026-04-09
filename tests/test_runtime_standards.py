import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tools.runtime_standards import AgentExecutionResult, ErrorCodes, build_result_message, log_event, read_events_by_task_id


class RuntimeStandardsTestCase(unittest.TestCase):
    """运行时标准工具测试集合，覆盖错误码消息与结构化日志输出。"""

    def test_build_result_message_contains_code_prefix(self):
        """标准结果消息应包含方括号错误码前缀。"""
        message = build_result_message(ErrorCodes.ENV_VERIFY_FAILED, "验证失败")
        self.assertEqual(message, "[ENV_VERIFY_FAILED] 验证失败")

    def test_agent_execution_result_to_message(self):
        """统一结果模型应可转换为标准消息格式。"""
        result = AgentExecutionResult(ok=False, code=ErrorCodes.ENV_VERIFY_FAILED, message="验证失败")
        self.assertEqual(result.to_message(), "[ENV_VERIFY_FAILED] 验证失败")

    @patch("tools.runtime_standards._append_log_line")
    def test_log_event_outputs_json(self, mock_append):
        """结构化日志输出应为可解析 JSON 且包含关键字段。"""
        log_event("OrchestratorAgent", "task_received", task_id="abc123", action="install_only")
        payload = json.loads(mock_append.call_args.args[0])

        self.assertEqual(payload["agent"], "OrchestratorAgent")
        self.assertEqual(payload["event"], "task_received")
        self.assertEqual(payload["task_id"], "abc123")
        self.assertEqual(payload["action"], "install_only")

    def test_log_event_persists_to_file(self):
        """结构化日志应可落盘到 JSONL 文件。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_file_path = os.path.join(temp_dir, "events.jsonl")
            log_event("InstallerAgent", "installer_downloaded", task_id="t1", log_file_path=log_file_path, save_path="a.exe")
            self.assertTrue(os.path.exists(log_file_path))
            with open(log_file_path, "r", encoding="utf-8") as file_obj:
                lines = [line.strip() for line in file_obj if line.strip()]
            self.assertEqual(len(lines), 1)
            payload = json.loads(lines[0])
            self.assertEqual(payload["task_id"], "t1")
            self.assertEqual(payload["event"], "installer_downloaded")

    def test_read_events_by_task_id_filters_events(self):
        """按 task_id 检索应仅返回目标任务日志。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            log_file_path = os.path.join(temp_dir, "events.jsonl")
            log_event("OrchestratorAgent", "task_received", task_id="t1", log_file_path=log_file_path)
            log_event("OrchestratorAgent", "task_received", task_id="t2", log_file_path=log_file_path)
            log_event("InstallerAgent", "installer_downloaded", task_id="t1", log_file_path=log_file_path)
            events = read_events_by_task_id("t1", log_file_path=log_file_path)
            self.assertEqual(len(events), 2)
            self.assertTrue(all(item.get("task_id") == "t1" for item in events))


if __name__ == "__main__":
    unittest.main()

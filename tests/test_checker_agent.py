import unittest
from unittest.mock import patch, Mock
from agents.checker_agent import CheckerAgent
from tools.runtime_standards import ErrorCodes
from tools.system_utils import CommandResult


class CheckerAgentTestCase(unittest.TestCase):
    """审查Agent测试集合，覆盖依赖检查和环境生效校验关键分支。"""

    def setUp(self):
        """初始化待测审查Agent。"""
        self.agent = CheckerAgent()

    @patch("agents.checker_agent.LocalCommandExecutor.run_command")
    def test_check_dependency_satisfied(self, mock_run_command):
        """依赖满足最低版本时返回成功结果。"""
        mock_run_command.return_value = CommandResult(True, "v22.1.0", "", 0)

        result = self.agent.check_dependency("nodejs", "20.0.0")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, "DEPENDENCY_SATISFIED")
        self.assertIn("依赖满足", result.message)

    @patch("agents.checker_agent.LocalCommandExecutor.run_command")
    def test_check_dependency_version_too_low(self, mock_run_command):
        """依赖版本低于要求时返回版本过低错误码。"""
        mock_run_command.return_value = CommandResult(True, "v16.20.0", "", 0)

        result = self.agent.check_dependency("nodejs", "20.0.0")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, "DEPENDENCY_VERSION_TOO_LOW")

    def test_check_dependency_unknown_strategy(self):
        """未知依赖检测策略时返回明确错误码，但允许继续（ok=True）。"""
        result = self.agent.check_dependency("rustup", "1.0.0")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, ErrorCodes.UNKNOWN_DEPENDENCY_STRATEGY)

    @patch("agents.checker_agent.LocalCommandExecutor.run_command")
    def test_verify_env_effective_requires_expected_path(self, mock_run_command):
        """命令可识别但未命中预期路径时判定失败。"""
        mock_run_command.return_value = CommandResult(True, r"C:\Windows\System32\git.exe", "", 0)

        result = self.agent.verify_env_effective("git", expected_path=r"C:\Program Files\Git\cmd")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.CHECK_ENV_PATH_MISMATCH)


if __name__ == "__main__":
    unittest.main()

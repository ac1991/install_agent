import unittest
from unittest.mock import Mock

from agents.env_config_agent import EnvConfigAgent
from tools.runtime_standards import AgentExecutionResult
from tools.runtime_standards import ErrorCodes


class EnvConfigAgentTestCase(unittest.TestCase):
    """环境Agent测试集合，覆盖路径缺失、写入失败与验证失败分支。"""

    def setUp(self):
        """初始化待测环境Agent。"""
        self.checker = Mock()
        self.agent = EnvConfigAgent(checker=self.checker)

    def test_execute_when_path_not_found(self):
        """找不到目标路径时返回路径缺失错误码。"""
        self.agent.finder.find_path = Mock(return_value=None)

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.ENV_PATH_NOT_FOUND)

    def test_execute_when_registry_write_failed(self):
        """注册表写入失败时返回写入失败错误码。"""
        self.agent.finder.find_path = Mock(return_value=r"C:\Program Files\Git")
        self.agent.editor.append_path = Mock(return_value=False)

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.ENV_REGISTRY_WRITE_FAILED)

    def test_execute_when_verify_failed(self):
        """写入成功但验证失败时返回验证失败错误码。"""
        self.agent.finder.find_path = Mock(return_value=r"C:\Program Files\Git")
        self.agent.editor.append_path = Mock(return_value=True)
        self.checker.verify_env_effective.return_value = AgentExecutionResult(
            ok=False, code=ErrorCodes.CHECK_ENV_FAILED, message="失败"
        )

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.ENV_VERIFY_FAILED)

    def test_execute_success(self):
        """写入成功且验证通过时返回成功错误码。"""
        self.agent.finder.find_path = Mock(return_value=r"C:\Program Files\Git")
        self.agent.editor.append_path = Mock(return_value=True)
        self.checker.verify_env_effective.return_value = AgentExecutionResult(
            ok=True, code=ErrorCodes.CHECK_ENV_VERIFIED, message="成功"
        )

        result = self.agent.execute("git")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, ErrorCodes.ENV_CONFIG_VERIFIED)


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch, Mock

from tools.system_utils import LocalCommandExecutor


class LocalCommandExecutorTestCase(unittest.TestCase):
    """命令执行器测试集合，覆盖成功、失败与参数化执行场景。"""

    def setUp(self):
        """初始化待测对象。"""
        self.executor = LocalCommandExecutor()

    @patch("tools.system_utils.subprocess.run")
    def test_run_command_success(self, mock_run):
        """命令成功时返回成功状态与标准输出。"""
        mock_run.return_value = Mock(returncode=0, stdout=b"Python 3.11.0\n", stderr=b"")

        result = self.executor.run_command(["python", "--version"])

        self.assertTrue(result.success)
        self.assertEqual(result.stdout, "Python 3.11.0")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 0)
        mock_run.assert_called_once()

    @patch("tools.system_utils.subprocess.run")
    def test_run_command_failure(self, mock_run):
        """命令失败时返回失败状态与错误输出。"""
        mock_run.return_value = Mock(returncode=1, stdout=b"", stderr=b"not found")

        result = self.executor.run_command(["unknown_command"])

        self.assertFalse(result.success)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "not found")
        self.assertEqual(result.returncode, 1)

    @patch("tools.system_utils.subprocess.run")
    def test_run_command_string_is_tokenized(self, mock_run):
        """字符串命令会被拆分为参数列表执行。"""
        mock_run.return_value = Mock(returncode=0, stdout=b"v22.0.0\n", stderr=b"")

        result = self.executor.run_command("node -v")

        self.assertTrue(result.success)
        called_args = mock_run.call_args.args[0]
        self.assertEqual(called_args, ["node", "-v"])

    @patch("tools.system_utils.subprocess.run")
    def test_run_command_and_get_output_backward_compatible(self, mock_run):
        """旧接口在成功场景下仍返回标准输出文本。"""
        mock_run.return_value = Mock(returncode=0, stdout=b"git version 2.47.0\n", stderr=b"")

        output = self.executor.run_command_and_get_output("git --version")

        self.assertEqual(output, "git version 2.47.0")


if __name__ == "__main__":
    unittest.main()

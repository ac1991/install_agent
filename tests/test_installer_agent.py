import hashlib
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from agents.installer_agent import InstallerAgent
from tools.runtime_standards import AgentExecutionResult, ErrorCodes
from tools.system_utils import CommandResult, InstallExecutionResult


class InstallerAgentTestCase(unittest.TestCase):
    """装包Agent测试集合，覆盖定位失败、执行失败与闭环验证分支。"""

    def setUp(self):
        """初始化待测装包Agent。"""
        self.checker = Mock()
        self.agent = InstallerAgent(checker=self.checker)

    def test_execute_when_package_not_found(self):
        """未找到安装包信息时返回明确错误码。"""
        self.agent.locator.find_package_info = Mock(return_value=None)
        self.agent.locator.search_package_info = Mock(return_value=None)

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND)

    def test_execute_openclaw_uses_fallback_strategy(self):
        """OpenClaw 找不到安装包时应通过 ProviderRegistry 回退安装。"""
        self.agent.locator.find_package_info = Mock(return_value=None)
        self.agent.registry.install_with_fallback = Mock(
            return_value=AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message="npm 安装成功")
        )

        result = self.agent.execute("openclaw")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_VERIFIED)
        self.agent.registry.install_with_fallback.assert_called_once()

    def test_execute_openclaw_fallback_verify_failed(self):
        """ProviderRegistry 回退安装失败且搜索重试也无结果时应返回 PACKAGE_NOT_FOUND。"""
        self.agent.locator.find_package_info = Mock(return_value=None)
        self.agent.locator.search_package_info = Mock(return_value=None)
        self.agent.registry.install_with_fallback = Mock(
            return_value=AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_MANAGER_FAILED, message="所有包管理器均安装失败")
        )

        result = self.agent.execute("openclaw")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND)

    def test_execute_retries_via_llm_when_package_not_found(self):
        """主链路未定位到安装包时应通过LLM候选包名重试安装。"""
        llm_parser = Mock()
        llm_parser.parse_instruction = Mock(return_value={"action": "install_only", "app_name": "git", "env_path": ""})
        agent = InstallerAgent(checker=self.checker, llm_parser=llm_parser)
        agent.locator.find_package_info = Mock(side_effect=[
            None,
            {"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe"}
        ])
        agent._download_installer = Mock(return_value=(True, "下载成功"))
        agent._verify_installer_hash = Mock(return_value=(True, "hash ok", "INSTALLER_VERIFIED"))
        agent._verify_installer_signature = Mock(return_value=(True, "signature ok", "INSTALLER_VERIFIED"))
        agent.installer.install = Mock(return_value=InstallExecutionResult(success=True, returncode=0, message=""))
        self.checker.verify_installation.return_value = AgentExecutionResult(
            ok=True, code=ErrorCodes.CHECK_INSTALLATION_VERIFIED, message="发现安装"
        )

        result = agent.execute("unknown-app")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_VERIFIED)
        llm_parser.parse_instruction.assert_called_once()

    def test_execute_package_not_found_contains_retry_failure_reasons(self):
        """LLM与搜索重试均失败时应输出可读失败原因。"""
        llm_parser = Mock()
        llm_parser.parse_instruction = Mock(return_value=None)
        agent = InstallerAgent(checker=self.checker, llm_parser=llm_parser)
        agent.locator.find_package_info = Mock(return_value=None)
        agent.locator.search_package_info = Mock(return_value=None)

        result = agent.execute("unknown-app")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND)
        self.assertIn("LLM重试失败", result.message)
        self.assertIn("搜索重试失败", result.message)

    @patch("agents.installer_agent.InstallerAgent._verify_installer_signature")
    @patch("agents.installer_agent.InstallerAgent._verify_installer_hash")
    @patch("agents.installer_agent.InstallerAgent._download_installer")
    def test_execute_when_install_fails(self, mock_download, mock_verify_hash, mock_verify_signature):
        """安装执行失败时返回执行失败错误码。"""
        self.agent.locator.find_package_info = Mock(
            return_value={"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe"}
        )
        mock_download.return_value = (True, "下载成功")
        mock_verify_hash.return_value = (True, "hash ok", "INSTALLER_VERIFIED")
        mock_verify_signature.return_value = (True, "signature ok", "INSTALLER_VERIFIED")
        self.agent.installer.install = Mock(
            return_value=InstallExecutionResult(success=False, returncode=1603, message="msi failed")
        )

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_EXECUTION_FAILED)
        self.assertIn("1603", result.message)

    @patch("agents.installer_agent.InstallerAgent._verify_installer_signature")
    @patch("agents.installer_agent.InstallerAgent._verify_installer_hash")
    @patch("agents.installer_agent.InstallerAgent._download_installer")
    def test_execute_when_verify_failed(self, mock_download, mock_verify_hash, mock_verify_signature):
        """安装已执行但注册表未命中时返回验证失败错误码。"""
        self.agent.locator.find_package_info = Mock(
            return_value={"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe"}
        )
        mock_download.return_value = (True, "下载成功")
        mock_verify_hash.return_value = (True, "hash ok", "INSTALLER_VERIFIED")
        mock_verify_signature.return_value = (True, "signature ok", "INSTALLER_VERIFIED")
        self.agent.installer.install = Mock(
            return_value=InstallExecutionResult(success=True, returncode=0, message="")
        )
        self.checker.verify_installation.return_value = AgentExecutionResult(
            ok=False, code=ErrorCodes.CHECK_INSTALLATION_NOT_FOUND, message="未发现安装"
        )

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_VERIFY_FAILED)

    @patch("agents.installer_agent.InstallerAgent._verify_installer_signature")
    @patch("agents.installer_agent.InstallerAgent._verify_installer_hash")
    @patch("agents.installer_agent.InstallerAgent._download_installer")
    def test_execute_success(self, mock_download, mock_verify_hash, mock_verify_signature):
        """安装执行成功且注册表验证通过时返回成功。"""
        self.agent.locator.find_package_info = Mock(
            return_value={"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe"}
        )
        mock_download.return_value = (True, "下载成功")
        mock_verify_hash.return_value = (True, "hash ok", "INSTALLER_VERIFIED")
        mock_verify_signature.return_value = (True, "signature ok", "INSTALLER_VERIFIED")
        self.agent.installer.install = Mock(
            return_value=InstallExecutionResult(success=True, returncode=0, message="")
        )
        self.checker.verify_installation.return_value = AgentExecutionResult(
            ok=True, code=ErrorCodes.CHECK_INSTALLATION_VERIFIED, message="发现安装"
        )

        result = self.agent.execute("git")

        self.assertTrue(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_VERIFIED)

    @patch("agents.installer_agent.InstallerAgent._download_installer")
    def test_execute_when_hash_mismatch(self, mock_download):
        """哈希校验失败时应直接返回哈希错误码。"""
        self.agent.locator.find_package_info = Mock(
            return_value={"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe", "sha256": "abc", "hash_required": True}
        )
        mock_download.return_value = (True, "下载成功")
        self.agent._verify_installer_hash = Mock(return_value=(False, "哈希不匹配", "INSTALLER_HASH_MISMATCH"))

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_HASH_MISMATCH)

    @patch("agents.installer_agent.InstallerAgent._verify_installer_hash")
    @patch("agents.installer_agent.InstallerAgent._download_installer")
    def test_execute_when_signature_untrusted(self, mock_download, mock_verify_hash):
        """签名校验失败时应直接返回签名错误码。"""
        self.agent.locator.find_package_info = Mock(
            return_value={"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe", "signature_required": True}
        )
        mock_download.return_value = (True, "下载成功")
        mock_verify_hash.return_value = (True, "hash ok", "INSTALLER_VERIFIED")
        self.agent._verify_installer_signature = Mock(return_value=(False, "签名不可信", "INSTALLER_SIGNATURE_UNTRUSTED"))

        result = self.agent.execute("git")

        self.assertFalse(result.ok)
        self.assertEqual(result.code, ErrorCodes.INSTALLER_SIGNATURE_UNTRUSTED)

    def test_verify_installer_hash_success(self):
        """提供正确 SHA256 时应校验通过。"""
        with tempfile.NamedTemporaryFile(delete=False) as file_obj:
            file_obj.write(b"abc123")
            temp_file_path = file_obj.name
        try:
            expected = hashlib.sha256(b"abc123").hexdigest()
            ok, _, code = self.agent._verify_installer_hash(temp_file_path, expected_sha256=expected, hash_required=True)
            self.assertTrue(ok)
            self.assertEqual(code, "INSTALLER_VERIFIED")
        finally:
            if os.path.exists(temp_file_path):
                os.remove(temp_file_path)

    @patch("agents.installer_agent.subprocess.run")
    def test_verify_installer_signature_required_valid(self, mock_run):
        """启用签名校验且状态为 Valid 时应通过。"""
        mock_run.return_value = Mock(returncode=0, stdout="Valid\n", stderr="")
        ok, _, code = self.agent._verify_installer_signature("fake.exe", signature_required=True)
        self.assertTrue(ok)
        self.assertEqual(code, "INSTALLER_VERIFIED")


if __name__ == "__main__":
    unittest.main()

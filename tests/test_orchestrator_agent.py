import unittest
from unittest.mock import Mock, patch

from agents.orchestrator_agent import OrchestratorAgent
from tools.runtime_standards import AgentExecutionResult, ErrorCodes


class OrchestratorAgentTestCase(unittest.TestCase):
    """主管Agent测试集合，覆盖任务ID向子流程传递行为。"""

    @patch("agents.orchestrator_agent.uuid.uuid4")
    def test_process_passes_task_id_to_install_and_env(self, mock_uuid4):
        """协同作战场景下应将同一任务ID传给安装和环境Agent。"""
        mock_uuid4.return_value = "abcdef123456"
        agent = OrchestratorAgent()
        agent.llm.parse_instruction = Mock(
            return_value={"action": "install_and_config", "app_name": "git", "env_path": r"C:\Program Files\Git\cmd"}
        )
        agent.checker_agent.verify_installation = Mock(side_effect=[
            AgentExecutionResult(ok=False, code=ErrorCodes.CHECK_INSTALLATION_NOT_FOUND, message="not found"),
            AgentExecutionResult(ok=True, code=ErrorCodes.CHECK_INSTALLATION_VERIFIED, message="ok")
        ])
        agent.installer_agent.executor.run_command = Mock(return_value=Mock(success=False))
        agent.knowledge_base.get_dependencies = Mock(return_value=[])
        agent.installer_agent.execute = Mock(
            return_value=AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message="ok")
        )
        agent.env_agent.execute = Mock(
            return_value=AgentExecutionResult(ok=True, code=ErrorCodes.ENV_CONFIG_VERIFIED, message="ok")
        )

        agent.process("帮我安装并配置 git")

        install_kwargs = agent.installer_agent.execute.call_args.kwargs
        env_kwargs = agent.env_agent.execute.call_args.kwargs
        self.assertEqual(install_kwargs.get("task_id"), "abcdef12")
        self.assertEqual(env_kwargs.get("task_id"), "abcdef12")

    @patch("agents.orchestrator_agent.log_event")
    @patch("agents.orchestrator_agent.uuid.uuid4")
    def test_process_install_only_retries_with_llm_candidate(self, mock_uuid4, mock_log_event):
        """安装包首次定位失败时应在同一流程内触发LLM重试并完成安装。"""
        mock_uuid4.return_value = "abcdef123456"
        agent = OrchestratorAgent()
        agent.llm.parse_instruction = Mock(side_effect=[
            {"action": "install_only", "app_name": "unknown-app", "env_path": ""},
            {"action": "install_only", "app_name": "git", "env_path": ""}
        ])
        agent.knowledge_base.get_dependencies = Mock(return_value=[])
        agent.installer_agent.locator.find_package_info = Mock(side_effect=[
            None,
            {"url": "https://example.com/git.exe", "silent_args": ["/S"], "type": "exe"}
        ])
        agent.installer_agent.locator.search_package_info = Mock(return_value=None)
        agent.installer_agent._download_installer = Mock(return_value=(True, "下载成功"))
        agent.installer_agent._verify_installer_hash = Mock(return_value=(True, "hash ok", "INSTALLER_VERIFIED"))
        agent.installer_agent._verify_installer_signature = Mock(return_value=(True, "signature ok", "INSTALLER_VERIFIED"))
        agent.installer_agent.installer.install = Mock(return_value=Mock(success=True, returncode=0, message=""))
        agent.checker_agent.verify_installation = Mock(side_effect=[
            AgentExecutionResult(ok=False, code=ErrorCodes.CHECK_INSTALLATION_NOT_FOUND, message="not found"),
            AgentExecutionResult(ok=True, code=ErrorCodes.CHECK_INSTALLATION_VERIFIED, message="ok")
        ])
        agent.installer_agent.executor.run_command = Mock(return_value=Mock(success=False))

        agent.process("帮我安装 unknown-app")

        self.assertEqual(agent.llm.parse_instruction.call_count, 2)
        self.assertTrue(any(
            call.args[1] == "task_completed" and call.kwargs.get("success") is True
            for call in mock_log_event.call_args_list
        ))

    @patch("agents.orchestrator_agent.log_event")
    @patch("agents.orchestrator_agent.uuid.uuid4")
    def test_process_install_only_logs_failure_reason_after_retry(self, mock_uuid4, mock_log_event):
        """安装重试链路失败时应在任务完成日志中输出失败原因。"""
        mock_uuid4.return_value = "abcdef123456"
        agent = OrchestratorAgent()
        agent.llm.parse_instruction = Mock(side_effect=[
            {"action": "install_only", "app_name": "unknown-app", "env_path": ""},
            None
        ])
        agent.knowledge_base.get_dependencies = Mock(return_value=[])
        agent.checker_agent.verify_installation = Mock(
            return_value=AgentExecutionResult(ok=False, code=ErrorCodes.CHECK_INSTALLATION_NOT_FOUND, message="not found")
        )
        agent.installer_agent.executor.run_command = Mock(return_value=Mock(success=False))
        agent.installer_agent.locator.find_package_info = Mock(return_value=None)
        agent.installer_agent.locator.search_package_info = Mock(return_value=None)

        agent.process("帮我安装 unknown-app")

        completed_messages = [
            call.kwargs.get("message", "")
            for call in mock_log_event.call_args_list
            if call.args[1] == "task_completed"
        ]
        self.assertEqual(len(completed_messages), 1)
        self.assertIn(ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND, completed_messages[0])
        self.assertIn("LLM重试失败", completed_messages[0])


if __name__ == "__main__":
    unittest.main()

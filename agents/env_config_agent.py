import os
from tools.runtime_standards import AgentExecutionResult, ErrorCodes, log_event
from tools.system_utils import LocalAppFinder, SystemEnvEditor
from agents.checker_agent import CheckerAgent

class EnvConfigAgent:
    """
    【专职 Agent 2】：负责处理与“环境变量”相关的一切杂活。
    集成自动验证逻辑，确保 PATH 配置确实生效。
    """
    def __init__(self, checker: CheckerAgent):
        """初始化环境Agent，注入路径查找器、注册表编辑器和审查器。"""
        self.finder = LocalAppFinder()
        self.editor = SystemEnvEditor()
        self.checker = checker
        
    def execute(self, app_name: str, explicit_path: str = None, task_id: str = None) -> AgentExecutionResult:
        """执行环境配置任务，并进行生效验证。"""
        log_event("EnvConfigAgent", "env_config_request_received", task_id=task_id, app_name=app_name)
        target_path = explicit_path
        if not target_path:
            target_path = self.finder.find_path(app_name)
            
        if not target_path:
            return AgentExecutionResult(ok=False, code=ErrorCodes.ENV_PATH_NOT_FOUND, message="未在本地找到该软件，无法配置")
            
        if "git" in app_name.lower():
            cmd_path = os.path.join(target_path, "cmd")
            if os.path.exists(cmd_path):
                target_path = cmd_path
            
        log_event("EnvConfigAgent", "env_registry_write_started", task_id=task_id, target_path=target_path)
        if self.editor.append_path(target_path):
            command_to_test = self._resolve_command_name(app_name)
            verify_result = self.checker.verify_env_effective(command_to_test, expected_path=target_path)
            if verify_result.ok:
                return AgentExecutionResult(ok=True, code=ErrorCodes.ENV_CONFIG_VERIFIED, message="环境变量配置成功并验证生效")
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.ENV_VERIFY_FAILED,
                message="注册表已写入，但系统广播未能使新进程识别到预期命令路径，可能需要手动重启终端"
            )
        return AgentExecutionResult(ok=False, code=ErrorCodes.ENV_REGISTRY_WRITE_FAILED, message="注册表写入失败")

    def _resolve_command_name(self, app_name: str) -> str:
        """根据应用名推导需要验证的命令名。"""
        if "node" in app_name.lower():
            return "node"
        if "git" in app_name.lower():
            return "git"
        return app_name.split('.')[0]

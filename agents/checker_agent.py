import re
from dataclasses import dataclass
from typing import Optional, Tuple
from tools.runtime_standards import AgentExecutionResult, ErrorCodes, log_event
from tools.system_utils import LocalCommandExecutor, LocalAppFinder


@dataclass
class DependencyCheckResult:
    """依赖检查结果模型，用于统一依赖检查状态与上下文信息。"""
    ok: bool
    code: str
    message: str
    local_version: Optional[str]
    required_version: str
    command: Optional[str]
    stderr: Optional[str]

class CheckerAgent:
    """
    【专职 Agent 3】：环境检测与结果验证员。
    负责执行多维度的验证任务，确保安装和配置确实达到了业务预期。
    """
    def __init__(self):
        self.executor = LocalCommandExecutor()
        self.finder = LocalAppFinder()

    def _parse_version(self, version_str: str) -> Tuple[int, ...]:
        numbers = re.findall(r'\d+', version_str)
        return tuple(map(int, numbers)) if numbers else (0,)

    def check_dependency(self, dep_name: str, min_version: str) -> DependencyCheckResult:
        """检查依赖是否满足最低版本要求，并返回结构化检查结果。"""
        log_event("CheckerAgent", "dependency_check_started", dependency=dep_name, min_version=min_version)
        check_commands = {"nodejs": "node -v", "python": "python --version", "git": "git --version"}
        cmd = check_commands.get(dep_name.lower())
        if not cmd:
            # 如果是未知的依赖检测策略，不能直接报错导致整个流程崩溃，应该默认返回成功，或者作为一个 warning
            log_event("CheckerAgent", "dependency_check_warning", dependency=dep_name, message="未知的依赖检测策略，跳过检查")
            return DependencyCheckResult(
                ok=True,
                code=ErrorCodes.UNKNOWN_DEPENDENCY_STRATEGY,
                message=f"未实现 {dep_name} 的专项检查，跳过",
                local_version="unknown",
                required_version=min_version,
                command=None,
                stderr=None
            )

        command_result = self.executor.run_command(cmd)
        if not command_result.success:
            return DependencyCheckResult(
                ok=False,
                code=ErrorCodes.DEPENDENCY_NOT_FOUND,
                message=f"未找到 {dep_name}",
                local_version=None,
                required_version=min_version,
                command=cmd,
                stderr=command_result.stderr
            )
        
        output = command_result.stdout
        local_v = self._parse_version(output)
        req_v = self._parse_version(min_version)
        if local_v >= req_v:
            return DependencyCheckResult(
                ok=True,
                code=ErrorCodes.DEPENDENCY_SATISFIED,
                message=f"依赖满足 ({output} >= {min_version})",
                local_version=output,
                required_version=min_version,
                command=cmd,
                stderr=None
            )

        return DependencyCheckResult(
            ok=False,
            code=ErrorCodes.DEPENDENCY_VERSION_TOO_LOW,
            message=f"版本过低 ({output} < {min_version})",
            local_version=output,
            required_version=min_version,
            command=cmd,
            stderr=None
        )

    def verify_installation(self, app_name: str) -> AgentExecutionResult:
        """验证应用是否已注册到系统，并返回统一执行结果。"""
        log_event("CheckerAgent", "installation_verify_started", app_name=app_name)
        install_path = self.finder.find_path(app_name)
        if install_path:
            log_event("CheckerAgent", "installation_verified", app_name=app_name, install_path=install_path)
            return AgentExecutionResult(
                ok=True,
                code=ErrorCodes.CHECK_INSTALLATION_VERIFIED,
                message=f"已在注册表中发现应用安装记录: {install_path}",
                details={"install_path": install_path}
            )
        log_event("CheckerAgent", "installation_verify_failed", app_name=app_name)
        return AgentExecutionResult(
            ok=False,
            code=ErrorCodes.CHECK_INSTALLATION_NOT_FOUND,
            message="注册表中未发现应用安装记录"
        )

    def verify_env_effective(self, command_name: str, expected_path: str = None) -> AgentExecutionResult:
        """验证环境变量是否生效，可选校验命中路径是否包含预期目录。"""
        log_event("CheckerAgent", "env_verify_started", command_name=command_name, expected_path=expected_path)
        check_cmd = f"where {command_name}"
        result = self.executor.run_command(check_cmd, use_shell=True)
        if result.success and result.stdout:
            first_hit = result.stdout.splitlines()[0]
            if expected_path and expected_path.lower() not in first_hit.lower():
                log_event("CheckerAgent", "env_verify_failed_path_mismatch", command_name=command_name, first_hit=first_hit, expected_path=expected_path)
                return AgentExecutionResult(
                    ok=False,
                    code=ErrorCodes.CHECK_ENV_PATH_MISMATCH,
                    message=f"命令可识别但未命中预期路径: {first_hit}",
                    details={"first_hit": first_hit, "expected_path": expected_path}
                )
            log_event("CheckerAgent", "env_verified", command_name=command_name, first_hit=first_hit)
            return AgentExecutionResult(
                ok=True,
                code=ErrorCodes.CHECK_ENV_VERIFIED,
                message=f"环境变量生效，命中路径: {first_hit}",
                details={"first_hit": first_hit}
            )
        log_event("CheckerAgent", "env_verify_failed", command_name=command_name, stderr=result.stderr)
        return AgentExecutionResult(
            ok=False,
            code=ErrorCodes.CHECK_ENV_FAILED,
            message=f"新进程无法识别命令: {command_name}",
            details={"stderr": result.stderr}
        )

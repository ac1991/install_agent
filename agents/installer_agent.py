import os
import urllib.request
import hashlib
import subprocess
from typing import Tuple, Optional, Dict, List
from tools.package_locator import PackageLocator
from tools.runtime_standards import AgentExecutionResult, ErrorCodes, log_event
from tools.system_utils import LocalCommandExecutor, UACInstaller
from agents.checker_agent import CheckerAgent

class InstallerAgent:
    """
    【专职 Agent 1】：负责处理与“下载”和“安装”相关的一切杂活。
    集成自动验证逻辑，确保安装确实成功。
    """
    def __init__(self, checker: CheckerAgent, llm_parser=None):
        """初始化装包Agent，注入定位器、安装器和审查器。"""
        self.locator = PackageLocator()
        self.installer = UACInstaller()
        self.executor = LocalCommandExecutor()
        self.checker = checker
        self.llm_parser = llm_parser
        
    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行卸载任务。优先使用 winget uninstall。"""
        log_event("InstallerAgent", "uninstall_request_received", task_id=task_id, app_name=app_name)
        
        # 针对 npm 等包管理器的特殊处理
        app_name_lower = app_name.lower()
        if app_name_lower == "openclaw":
            cmd = "npm uninstall -g openclaw"
            res = self.executor.run_command(cmd)
            if res.success:
                log_event("InstallerAgent", "uninstall_succeeded", task_id=task_id, app_name=app_name, method="npm")
                return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message="成功通过 npm 卸载了 OpenClaw")
            else:
                return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED", message=f"npm 卸载失败: {res.stderr}")

        # 通用应用使用 winget
        cmd = f"winget uninstall --name \"{app_name}\" --silent --accept-source-agreements"
        res = self.executor.run_command(cmd)
        
        if res.success or "成功" in str(res.stdout) or "Successfully" in str(res.stdout):
            log_event("InstallerAgent", "uninstall_succeeded", task_id=task_id, app_name=app_name, method="winget")
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"成功通过 Winget 卸载了 {app_name}")
        elif "未找到与输入条件匹配的" in str(res.stdout) or "No installed package found" in str(res.stdout):
            # 软件本来就没装
            log_event("InstallerAgent", "uninstall_skipped", task_id=task_id, app_name=app_name, reason="not_installed")
            return AgentExecutionResult(ok=True, code="UNINSTALL_SKIPPED", message=f"未在系统中找到 {app_name}，无需卸载")
        else:
            log_event("InstallerAgent", "uninstall_failed", task_id=task_id, app_name=app_name, error=res.stderr or str(res.stdout))
            return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED", message=f"卸载失败: {res.stderr or res.stdout}")

    def execute(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行安装任务，并在完成后进行闭环验证。"""
        log_event("InstallerAgent", "install_request_received", task_id=task_id, app_name=app_name)
        
        # 预检已在 OrchestratorAgent 中全局处理，这里只需专注执行
        pkg_info = self.locator.find_package_info(app_name)
        if not pkg_info:
            fallback_result = self._install_by_fallback_strategy(app_name, task_id=task_id)
            if fallback_result is not None:
                if fallback_result.ok:
                    return fallback_result
                log_event("InstallerAgent", "fallback_install_failed", task_id=task_id, app_name=app_name, message=fallback_result.to_message())
            retry_pkg_info, retry_app_name, retry_reasons = self._resolve_package_with_intelligence(app_name, task_id=task_id)
            if retry_pkg_info:
                retry_result = self._execute_with_package(retry_app_name, retry_pkg_info, task_id=task_id)
                if retry_result.ok:
                    return retry_result
                retry_message = f"{retry_result.message}；重试链路: {'；'.join(retry_reasons) if retry_reasons else 'LLM/搜索重试触发'}"
                return AgentExecutionResult(ok=False, code=retry_result.code, message=retry_message)
            failure_reasons = []
            if fallback_result is not None and not fallback_result.ok:
                failure_reasons.append(f"包管理器回退失败: {fallback_result.message}")
            failure_reasons.extend(retry_reasons)
            if fallback_result is not None and not fallback_result.ok:
                return AgentExecutionResult(
                    ok=False,
                    code=fallback_result.code,
                    message=f"{fallback_result.message}；LLM/搜索重试失败: {'；'.join(retry_reasons) if retry_reasons else '未获得替代安装源'}"
                )
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND,
                message=f"未能找到下载链接。{';'.join(failure_reasons) if failure_reasons else '无可用安装源'}"
            )

        primary_result = self._execute_with_package(app_name, pkg_info, task_id=task_id)
        if primary_result.ok:
            return primary_result
        if primary_result.code not in {ErrorCodes.INSTALLER_DOWNLOAD_FAILED, ErrorCodes.INSTALLER_EXECUTION_FAILED, ErrorCodes.INSTALLER_VERIFY_FAILED}:
            return primary_result
        retry_pkg_info, retry_app_name, retry_reasons = self._resolve_package_with_intelligence(app_name, task_id=task_id)
        if not retry_pkg_info:
            return AgentExecutionResult(
                ok=False,
                code=primary_result.code,
                message=f"{primary_result.message}；重试链路失败: {'；'.join(retry_reasons) if retry_reasons else '未获得替代安装源'}"
            )
        if retry_app_name.lower() == app_name.lower() and retry_pkg_info.get("url") == pkg_info.get("url"):
            return AgentExecutionResult(
                ok=False,
                code=primary_result.code,
                message=f"{primary_result.message}；重试链路未提供新安装源"
            )
        log_event("InstallerAgent", "install_retry_started", task_id=task_id, app_name=app_name, retry_app_name=retry_app_name)
        retry_result = self._execute_with_package(retry_app_name, retry_pkg_info, task_id=task_id)
        if retry_result.ok:
            return retry_result
        return AgentExecutionResult(
            ok=False,
            code=retry_result.code,
            message=f"{primary_result.message}；重试后仍失败: {retry_result.message}"
        )

    def _execute_with_package(self, app_name: str, pkg_info: Dict, task_id: str = None) -> AgentExecutionResult:
        """基于已解析安装包信息执行下载、安装与验证。"""
        save_path = os.path.join(os.getcwd(), f"{app_name}_installer.{pkg_info.get('type', 'exe')}")
        pkg_url = pkg_info.get("url")
        if not pkg_url:
            return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_URL_MISSING, message="安装包信息缺少下载地址")

        downloaded, download_msg = self._download_installer(pkg_url, save_path)
        if not downloaded:
            return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_DOWNLOAD_FAILED, message=download_msg)

        log_event("InstallerAgent", "installer_downloaded", task_id=task_id, save_path=save_path)
        hash_ok, hash_msg, hash_code = self._verify_installer_hash(
            save_path=save_path,
            expected_sha256=pkg_info.get("sha256"),
            hash_required=bool(pkg_info.get("hash_required", False))
        )
        if not hash_ok:
            return AgentExecutionResult(ok=False, code=hash_code, message=hash_msg)
        log_event("InstallerAgent", "installer_hash_verified", task_id=task_id, save_path=save_path)
        sign_ok, sign_msg, sign_code = self._verify_installer_signature(
            save_path=save_path,
            signature_required=bool(pkg_info.get("signature_required", False))
        )
        if not sign_ok:
            return AgentExecutionResult(ok=False, code=sign_code, message=sign_msg)
        log_event("InstallerAgent", "installer_signature_verified", task_id=task_id, save_path=save_path)
        log_event("InstallerAgent", "installer_execution_started", task_id=task_id, save_path=save_path)
        install_result = self.installer.install(save_path, pkg_info.get("silent_args", []))
        if not install_result.success:
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.INSTALLER_EXECUTION_FAILED,
                message=f"安装执行失败: {install_result.message} (code={install_result.returncode})"
            )
        
        verify_result = self.checker.verify_installation(app_name)
        if verify_result.ok:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message="安装成功并通过注册表验证")

        return AgentExecutionResult(
            ok=False,
            code=ErrorCodes.INSTALLER_VERIFY_FAILED,
            message="安装程序已执行，但在系统中未发现对应注册表记录，可能安装失败或被拦截"
        )

    def _resolve_package_with_intelligence(self, app_name: str, task_id: str = None) -> Tuple[Optional[Dict], str, List[str]]:
        """通过 LLM 与搜索能力重试解析安装包信息。"""
        reasons = []
        llm_pkg, llm_app_name, llm_reason = self._resolve_package_via_llm(app_name, task_id=task_id)
        if llm_pkg:
            return llm_pkg, llm_app_name, reasons
        if llm_reason:
            reasons.append(f"LLM重试失败: {llm_reason}")
        log_event("InstallerAgent", "intelligent_search_started", task_id=task_id, app_name=app_name)
        search_pkg = self.locator.search_package_info(app_name)
        if search_pkg:
            log_event("InstallerAgent", "intelligent_search_succeeded", task_id=task_id, app_name=app_name)
            return search_pkg, app_name, reasons
        reasons.append("搜索重试失败: 未找到可用安装源")
        log_event("InstallerAgent", "intelligent_search_failed", task_id=task_id, app_name=app_name)
        return None, app_name, reasons

    def _resolve_package_via_llm(self, app_name: str, task_id: str = None) -> Tuple[Optional[Dict], str, str]:
        """通过 LLM 解析候选包名并重试安装包定位。"""
        if not self.llm_parser:
            return None, app_name, "未配置LLM解析器"
        log_event("InstallerAgent", "intelligent_llm_started", task_id=task_id, app_name=app_name)
        llm_task = self.llm_parser.parse_instruction(f"请安装 {app_name}")
        candidate_name = (llm_task or {}).get("app_name")
        if not candidate_name:
            log_event("InstallerAgent", "intelligent_llm_failed", task_id=task_id, app_name=app_name, reason="未返回候选包名")
            return None, app_name, "未返回候选包名"
        llm_pkg_info = self.locator.find_package_info(candidate_name)
        if not llm_pkg_info:
            log_event("InstallerAgent", "intelligent_llm_failed", task_id=task_id, app_name=app_name, candidate_name=candidate_name, reason="候选包无可用安装源")
            return None, candidate_name, f"候选包 {candidate_name} 无可用安装源"
        log_event("InstallerAgent", "intelligent_llm_succeeded", task_id=task_id, app_name=app_name, candidate_name=candidate_name)
        return llm_pkg_info, candidate_name, ""

    def _download_installer(self, pkg_url: str, save_path: str) -> Tuple[bool, str]:
        """下载安装包并校验文件有效性。"""
        try:
            urllib.request.urlretrieve(pkg_url, save_path)
            if not os.path.exists(save_path):
                return False, "安装包下载完成但文件不存在"
            if os.path.getsize(save_path) <= 0:
                return False, "安装包文件为空"
            return True, "下载成功"
        except Exception as e:
            return False, f"下载异常: {e}"

    def _install_by_fallback_strategy(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """安装包定位失败时按应用策略回退安装。未命中策略返回 None。"""
        app_name_lower = app_name.lower()
        strategy_map = {
            "openclaw": {
                "install_cmd": "npm install -g openclaw@latest --registry=https://registry.npmmirror.com",
                "verify_cmd": "openclaw --version"
            }
        }
        strategy = strategy_map.get(app_name_lower)
        if not strategy:
            return None

        log_event("InstallerAgent", "fallback_install_started", task_id=task_id, app_name=app_name, strategy="package_manager")
        install_result = self.executor.run_command(strategy["install_cmd"])
        if not install_result.success:
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.INSTALLER_PACKAGE_MANAGER_FAILED,
                message=f"回退安装失败: {install_result.stderr or install_result.stdout}"
            )

        verify_result = self.executor.run_command(strategy["verify_cmd"])
        if not verify_result.success:
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.INSTALLER_PACKAGE_MANAGER_VERIFY_FAILED,
                message=f"回退安装后验证失败: {verify_result.stderr or verify_result.stdout}"
            )

        log_event("InstallerAgent", "fallback_install_succeeded", task_id=task_id, app_name=app_name, strategy="package_manager")
        return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message="已通过包管理器回退安装并验证成功")

    def _verify_installer_hash(self, save_path: str, expected_sha256: str = None, hash_required: bool = False) -> Tuple[bool, str, str]:
        """校验安装包 SHA256，支持按策略要求强制校验。"""
        if not expected_sha256:
            if hash_required:
                return False, "安装包缺少 SHA256 校验值", ErrorCodes.INSTALLER_HASH_MISSING
            return True, "未提供 SHA256，按策略跳过校验", ErrorCodes.INSTALLER_VERIFIED

        try:
            hash_obj = hashlib.sha256()
            with open(save_path, "rb") as file_obj:
                for chunk in iter(lambda: file_obj.read(8192), b""):
                    hash_obj.update(chunk)
            local_hash = hash_obj.hexdigest().lower()
            expected_hash = expected_sha256.lower()
            if local_hash != expected_hash:
                return False, f"安装包 SHA256 不匹配: local={local_hash}, expected={expected_hash}", ErrorCodes.INSTALLER_HASH_MISMATCH
            return True, "安装包 SHA256 校验通过", ErrorCodes.INSTALLER_VERIFIED
        except Exception as e:
            return False, f"安装包 SHA256 计算失败: {e}", ErrorCodes.INSTALLER_HASH_COMPUTE_FAILED

    def _verify_installer_signature(self, save_path: str, signature_required: bool = False) -> Tuple[bool, str, str]:
        """校验安装包 Authenticode 签名状态，支持按策略要求强制校验。"""
        if not signature_required:
            return True, "未启用签名强校验，按策略跳过", ErrorCodes.INSTALLER_VERIFIED

        command = [
            "powershell",
            "-NoProfile",
            "-Command",
            f"(Get-AuthenticodeSignature -FilePath '{save_path}').Status"
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0:
                return False, f"签名校验命令执行失败: {result.stderr.strip()}", ErrorCodes.INSTALLER_SIGNATURE_CHECK_FAILED
            status = result.stdout.strip()
            if status.lower() != "valid":
                return False, f"安装包签名不受信任: status={status}", ErrorCodes.INSTALLER_SIGNATURE_UNTRUSTED
            return True, "安装包签名校验通过", ErrorCodes.INSTALLER_VERIFIED
        except Exception as e:
            return False, f"签名校验异常: {e}", ErrorCodes.INSTALLER_SIGNATURE_CHECK_FAILED

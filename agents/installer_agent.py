import os
import urllib.request
import hashlib
import subprocess
import tempfile
from typing import Tuple, Optional, Dict, List
from tools.package_locator import PackageLocator
from tools.package_providers import ProviderRegistry
from tools.runtime_standards import AgentExecutionResult, ErrorCodes, log_event
from tools.system_utils import LocalCommandExecutor, UACInstaller
from agents.checker_agent import CheckerAgent

class InstallerAgent:
    """
    【专职 Agent 1】：负责处理与“下载”和“安装”相关的一切杂活。
    集成自动验证逻辑，确保安装确实成功。
    """
    def __init__(self, checker: CheckerAgent, llm_parser=None, registry: ProviderRegistry = None):
        self.locator = PackageLocator(registry=registry)
        self.registry = registry or ProviderRegistry.create_default()
        self.installer = UACInstaller()
        self.executor = LocalCommandExecutor()
        self.checker = checker
        self.llm_parser = llm_parser
        
    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行卸载，按优先级尝试各包管理器。"""
        log_event("InstallerAgent", "uninstall_request_received", task_id=task_id, app_name=app_name)
        result = self.registry.uninstall_with_fallback(app_name, task_id=task_id)
        if result.ok:
            log_event("InstallerAgent", "uninstall_succeeded", task_id=task_id, app_name=app_name)
        else:
            log_event("InstallerAgent", "uninstall_failed", task_id=task_id, app_name=app_name, error=result.message)
        return result

    def execute(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行安装任务，并在完成后进行闭环验证。"""
        log_event("InstallerAgent", "install_request_received", task_id=task_id, app_name=app_name)
        
        # 预检已在 OrchestratorAgent 中全局处理，这里只需专注执行
        pkg_info = self.locator.find_package_info(app_name)
        if not pkg_info:
            # 本地清单和 Winget 都未命中，直接尝试所有包管理器
            log_event("InstallerAgent", "fallback_install_started", task_id=task_id, app_name=app_name, strategy="provider_registry")
            result = self._install_via_providers(app_name, task_id=task_id)
            if result.ok:
                return result
            retry_pkg_info, retry_app_name, retry_reasons = self._resolve_package_with_intelligence(app_name, task_id=task_id)
            if retry_pkg_info:
                if retry_pkg_info.get("type") == "provider":
                    result = self._install_via_providers(retry_app_name, task_id=task_id)
                    if result.ok:
                        return result
                    return AgentExecutionResult(ok=False, code=result.code,
                        message=f"{result.message}；LLM/搜索重试后提供方安装仍失败")
                retry_result = self._execute_with_package(retry_app_name, retry_pkg_info, task_id=task_id)
                if retry_result.ok:
                    return retry_result
                return AgentExecutionResult(ok=False, code=retry_result.code,
                    message=f"{retry_result.message}；重试链路: {'；'.join(retry_reasons) if retry_reasons else 'LLM/搜索重试触发'}")
            failure_reasons = [f"包管理器回退失败: {result.message}"] if not result.ok else []
            failure_reasons.extend(retry_reasons)
            return AgentExecutionResult(
                ok=False,
                code=ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND,
                message=f"未能找到安装源。{'；'.join(failure_reasons) if failure_reasons else '无可用安装源'}"
            )

        # 如果是 provider 类型的包（无需下载URL），直接走 provider 安装
        if pkg_info.get("type") == "provider":
            provider_name = pkg_info.get("provider", "")
            provider_app = pkg_info.get("app_name", app_name)
            log_event("InstallerAgent", "provider_install_route", task_id=task_id, provider=provider_name, app_name=provider_app)
            return self._install_via_providers(provider_app, task_id=task_id)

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
        """基于已解析安装包信息执行下载、安装与验证，完成后自动清理临时文件。"""
        pkg_url = pkg_info.get("url")
        if not pkg_url:
            return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_URL_MISSING, message="安装包信息缺少下载地址")

        ext = pkg_info.get('type', 'exe')
        save_path = os.path.join(tempfile.gettempdir(), f"{app_name}_installer.{ext}")
        try:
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
        finally:
            if os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except OSError:
                    pass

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

    def _install_via_providers(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """通过包管理器注册表按优先级尝试安装。"""
        log_event("InstallerAgent", "fallback_install_started", task_id=task_id, app_name=app_name, strategy="provider_registry")
        return self.registry.install_with_fallback(app_name, task_id=task_id)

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

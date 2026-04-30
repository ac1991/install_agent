import abc
import re
from typing import Dict, List, Optional

from tools.runtime_standards import AgentExecutionResult, ErrorCodes, log_event
from tools.system_utils import LocalCommandExecutor


# 各操作超时策略（秒）：搜索/可用性检查要快，安装可以长一点
T_SEARCH = 15
T_AVAIL = 5
T_INSTALL = 120
T_UNINSTALL = 30
T_GET_VERSION = 10


class PackageProvider(abc.ABC):
    """包管理器抽象基类。子类实现 search / install / uninstall / is_available。"""

    def __init__(self, executor: LocalCommandExecutor = None):
        self.executor = executor or LocalCommandExecutor()

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """返回包管理器名称标识。"""

    @abc.abstractmethod
    def is_available(self) -> bool:
        """检查包管理器是否已安装在当前系统中。"""

    @abc.abstractmethod
    def search(self, app_name: str) -> Optional[Dict]:
        """搜索包，返回标准化的包信息字典，未找到返回 None。"""

    @abc.abstractmethod
    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行安装并返回结构化结果。"""

    @abc.abstractmethod
    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """执行卸载并返回结构化结果。"""

    def get_version(self, app_name: str) -> Optional[str]:
        return None


# ---------------------------------------------------------------------------
# Winget
# ---------------------------------------------------------------------------

class WingetProvider(PackageProvider):
    name = "winget"

    def is_available(self) -> bool:
        return self.executor.run_command("winget --version", timeout=T_AVAIL).success

    def search(self, app_name: str) -> Optional[Dict]:
        show = self.executor.run_command(
            ["winget", "show", app_name, "--accept-source-agreements"], timeout=T_SEARCH
        )
        if not show.success or "未找到" in show.stdout or "No package found" in show.stdout:
            return None
        return {"provider": self.name, "app_name": app_name,
                "install_cmd": f"winget install --name \"{app_name}\" --silent --accept-source-agreements"}

    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_install_started", task_id=task_id, provider=self.name, app_name=app_name)
        # Winget 搜索阶段用短超时，安装阶段给充足时间下载
        check = self.executor.run_command(
            ["winget", "show", app_name, "--accept-source-agreements"], timeout=T_SEARCH
        )
        if not check.success:
            return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND,
                                        message=f"Winget 未找到包: {app_name}")
        res = self.executor.run_command(
            f"winget install --name \"{app_name}\" --silent --accept-source-agreements", timeout=T_INSTALL
        )
        ok = res.success or "成功" in str(res.stdout) or "Successfully" in str(res.stdout)
        if ok:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message=f"Winget 安装 {app_name} 成功")
        return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_EXECUTION_FAILED,
                                    message=f"Winget 安装失败: {res.stderr or res.stdout}")

    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_uninstall_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(
            f"winget uninstall --name \"{app_name}\" --silent --accept-source-agreements", timeout=T_UNINSTALL
        )
        if res.success or "成功" in str(res.stdout) or "Successfully" in str(res.stdout):
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"Winget 卸载 {app_name} 成功")
        if "未找到" in str(res.stdout) or "No installed package found" in str(res.stdout):
            return AgentExecutionResult(ok=True, code="UNINSTALL_SKIPPED", message=f"系统中未找到 {app_name}")
        return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED",
                                    message=f"Winget 卸载失败: {res.stderr or res.stdout}")


# ---------------------------------------------------------------------------
# Chocolatey
# ---------------------------------------------------------------------------

class ChocolateyProvider(PackageProvider):
    name = "chocolatey"

    def is_available(self) -> bool:
        return self.executor.run_command("choco --version", timeout=T_AVAIL).success

    def search(self, app_name: str) -> Optional[Dict]:
        res = self.executor.run_command(["choco", "list", app_name, "--limit-output"], timeout=T_SEARCH)
        if not res.success or not res.stdout.strip():
            return None
        first_line = res.stdout.strip().splitlines()[0]
        pkg_name = first_line.split("|")[0] if "|" in first_line else app_name
        return {"provider": self.name, "app_name": pkg_name,
                "install_cmd": f"choco install {pkg_name} -y"}

    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_install_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"choco install {app_name} -y", timeout=T_INSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message=f"Chocolatey 安装 {app_name} 成功")
        return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_EXECUTION_FAILED,
                                    message=f"Chocolatey 安装失败: {res.stderr or res.stdout}")

    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_uninstall_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"choco uninstall {app_name} -y", timeout=T_UNINSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"Chocolatey 卸载 {app_name} 成功")
        return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED",
                                    message=f"Chocolatey 卸载失败: {res.stderr or res.stdout}")


# ---------------------------------------------------------------------------
# Scoop
# ---------------------------------------------------------------------------

class ScoopProvider(PackageProvider):
    name = "scoop"

    def is_available(self) -> bool:
        return self.executor.run_command("scoop --version", timeout=T_AVAIL).success

    def search(self, app_name: str) -> Optional[Dict]:
        res = self.executor.run_command(["scoop", "search", app_name], timeout=T_SEARCH)
        if not res.success or "No matches" in res.stdout or "未找到" in res.stdout:
            return None
        return {"provider": self.name, "app_name": app_name,
                "install_cmd": f"scoop install {app_name}"}

    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_install_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"scoop install {app_name}", timeout=T_INSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message=f"Scoop 安装 {app_name} 成功")
        return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_EXECUTION_FAILED,
                                    message=f"Scoop 安装失败: {res.stderr or res.stdout}")

    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_uninstall_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"scoop uninstall {app_name}", timeout=T_UNINSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"Scoop 卸载 {app_name} 成功")
        return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED",
                                    message=f"Scoop 卸载失败: {res.stderr or res.stdout}")


# ---------------------------------------------------------------------------
# npm
# ---------------------------------------------------------------------------

class NpmProvider(PackageProvider):
    name = "npm"

    def is_available(self) -> bool:
        return self.executor.run_command("npm --version", timeout=T_AVAIL).success

    def search(self, app_name: str) -> Optional[Dict]:
        res = self.executor.run_command(["npm", "search", app_name, "--json"], timeout=T_SEARCH)
        if not res.success:
            return None
        try:
            import json
            results = json.loads(res.stdout)
            if not results:
                return None
            pkg_name = results[0].get("name", app_name)
        except Exception:
            pkg_name = app_name
        return {"provider": self.name, "app_name": pkg_name,
                "install_cmd": f"npm install -g {pkg_name}"}

    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_install_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"npm install -g {app_name}", timeout=T_INSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message=f"npm 全局安装 {app_name} 成功")
        return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_MANAGER_FAILED,
                                    message=f"npm 安装失败: {res.stderr or res.stdout}")

    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_uninstall_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"npm uninstall -g {app_name}", timeout=T_UNINSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"npm 卸载 {app_name} 成功")
        return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED",
                                    message=f"npm 卸载失败: {res.stderr or res.stdout}")

    def get_version(self, app_name: str) -> Optional[str]:
        res = self.executor.run_command(f"npm list -g {app_name} --depth=0 --json", timeout=T_GET_VERSION)
        if not res.success:
            return None
        try:
            import json
            data = json.loads(res.stdout)
            deps = data.get("dependencies", {})
            if app_name in deps:
                return deps[app_name].get("version")
        except Exception:
            pass
        return None


# ---------------------------------------------------------------------------
# pip
# ---------------------------------------------------------------------------

class PipProvider(PackageProvider):
    name = "pip"

    def is_available(self) -> bool:
        return self.executor.run_command("pip --version", timeout=T_AVAIL).success

    def search(self, app_name: str) -> Optional[Dict]:
        res = self.executor.run_command(["pip", "index", "versions", app_name], timeout=T_SEARCH)
        if not res.success or "ERROR" in res.stderr:
            return None
        return {"provider": self.name, "app_name": app_name,
                "install_cmd": f"pip install {app_name}"}

    def install(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_install_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"pip install {app_name}", timeout=T_INSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code=ErrorCodes.INSTALLER_VERIFIED, message=f"pip 安装 {app_name} 成功")
        return AgentExecutionResult(ok=False, code=ErrorCodes.INSTALLER_PACKAGE_MANAGER_FAILED,
                                    message=f"pip 安装失败: {res.stderr or res.stdout}")

    def uninstall(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        log_event("PackageProvider", "provider_uninstall_started", task_id=task_id, provider=self.name, app_name=app_name)
        res = self.executor.run_command(f"pip uninstall {app_name} -y", timeout=T_UNINSTALL)
        if res.success:
            return AgentExecutionResult(ok=True, code="UNINSTALL_SUCCESS", message=f"pip 卸载 {app_name} 成功")
        return AgentExecutionResult(ok=False, code="UNINSTALL_FAILED",
                                    message=f"pip 卸载失败: {res.stderr or res.stdout}")

    def get_version(self, app_name: str) -> Optional[str]:
        res = self.executor.run_command(f"pip show {app_name}", timeout=T_GET_VERSION)
        if not res.success:
            return None
        m = re.search(r"Version:\s*(\S+)", res.stdout)
        return m.group(1) if m else None


# ---------------------------------------------------------------------------
# Provider Registry
# ---------------------------------------------------------------------------

class ProviderRegistry:
    """按优先级管理多个 PackageProvider，提供统一搜索和 fallback 安装/卸载。"""

    def __init__(self, providers: List[PackageProvider] = None):
        self._providers = providers or []
        self._available: Optional[List[PackageProvider]] = None

    def refresh(self) -> List[PackageProvider]:
        """刷新可用 provider 列表并返回。"""
        self._available = [p for p in self._providers if p.is_available()]
        return self._available

    @property
    def available(self) -> List[PackageProvider]:
        if self._available is None:
            self.refresh()
        return self._available

    def search_all(self, app_name: str) -> List[Dict]:
        """从所有可用 provider 搜索包，返回候选列表。"""
        results = []
        for provider in self.available:
            info = provider.search(app_name)
            if info:
                results.append(info)
        return results

    def install_with_fallback(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """按优先级依次尝试各 provider 安装，任一成功即返回。"""
        errors = []
        for provider in self.available:
            log_event("ProviderRegistry", "fallback_try", task_id=task_id, provider=provider.name, app_name=app_name)
            result = provider.install(app_name, task_id=task_id)
            if result.ok:
                log_event("ProviderRegistry", "fallback_success", task_id=task_id, provider=provider.name, app_name=app_name)
                return result
            errors.append(f"{provider.name}: {result.message}")
        return AgentExecutionResult(
            ok=False,
            code=ErrorCodes.INSTALLER_PACKAGE_NOT_FOUND,
            message=f"所有包管理器均安装失败 ({len(self.available)} 个可用)。详情: {'; '.join(errors) if errors else '无可用包管理器'}"
        )

    def uninstall_with_fallback(self, app_name: str, task_id: str = None) -> AgentExecutionResult:
        """按优先级依次尝试各 provider 卸载，任一成功即返回。"""
        errors = []
        for provider in self.available:
            result = provider.uninstall(app_name, task_id=task_id)
            if result.ok:
                return result
            errors.append(f"{provider.name}: {result.message}")
        return AgentExecutionResult(
            ok=False,
            code="UNINSTALL_FAILED",
            message=f"所有包管理器均卸载失败。{'; '.join(errors) if errors else '无可用包管理器'}"
        )

    @staticmethod
    def create_default() -> "ProviderRegistry":
        """创建默认优先级注册表: Winget → Chocolatey → Scoop → npm → pip。"""
        executor = LocalCommandExecutor()
        return ProviderRegistry([
            WingetProvider(executor=executor),
            ChocolateyProvider(executor=executor),
            ScoopProvider(executor=executor),
            NpmProvider(executor=executor),
            PipProvider(executor=executor),
        ])

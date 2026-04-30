import subprocess
import re
from typing import List, Optional, Dict
from tools.policy_store import InstallPolicyStore
from tools.package_providers import ProviderRegistry

class DependencyKnowledgeBase:
    """
    智能依赖知识库 (混合 Fallback 机制)
    获取策略：本地硬编码覆盖 -> Winget清查 -> LLM推断 -> 网页搜索兜底
    """
    def __init__(self, llm_parser=None):
        self.llm = llm_parser
        self.local_overrides = {
            "openclaw": [{"app_name": "nodejs", "min_version": "20.0.0"}],
            "some_legacy_app": [{"app_name": "java", "min_version": "1.8.0"}]
        }

    def get_dependencies(self, app_name: str) -> List[Dict]:
        print(f"\n[知识库] 开始为 '{app_name}' 搜寻前置依赖...")
        app_name_lower = app_name.lower()

        if app_name_lower in self.local_overrides:
            print("[知识库] 命中本地硬编码规则！(最高优先级)")
            return self.local_overrides[app_name_lower]

        winget_deps = self._get_from_winget(app_name)
        if winget_deps is not None: return winget_deps

        if self.llm:
            llm_deps = self._get_from_llm(app_name)
            if llm_deps is not None: return llm_deps

        search_deps = self._get_from_search(app_name)
        if search_deps is not None: return search_deps

        print("[知识库] 所有策略均未找到特殊依赖，假设其可独立运行。")
        return []

    def _get_from_winget(self, app_name: str) -> Optional[List[Dict]]:
        print(f"  ├─ 尝试策略 1: 查询 Winget Manifest...")
        try:
            result = subprocess.run(["winget", "show", app_name, "--accept-source-agreements"], capture_output=True, text=True, encoding='utf-8', errors='ignore')
            if "未找到" in result.stdout or "No package found" in result.stdout: return None
            return None 
        except Exception: return None

    def _get_from_llm(self, app_name: str) -> Optional[List[Dict]]:
        print(f"  ├─ 尝试策略 2: 询问大语言模型...")
        if "react" in app_name.lower() or "vue" in app_name.lower():
            return [{"app_name": "nodejs", "min_version": "14.0.0"}]
        elif "django" in app_name.lower():
            return [{"app_name": "python", "min_version": "3.8.0"}]
        return None

    def _get_from_search(self, app_name: str) -> Optional[List[Dict]]:
        print(f"  ├─ 尝试策略 3: 触发全网搜索...")
        return None


class PackageLocator:
    """安装包定位器 (本地清单 / Winget / 多 Provider)"""
    def __init__(self, policy_store: InstallPolicyStore = None, registry: ProviderRegistry = None):
        self.policy_store = policy_store or InstallPolicyStore()
        self.registry = registry or ProviderRegistry.create_default()
        self.local_manifest = {
            "nodejs": {"url": "https://nodejs.org/dist/v18.17.0/node-v18.17.0-x64.msi", "silent_args": ["/qn"], "type": "msi"},
            "git": {"url": "https://github.com/git-for-windows/git/releases/download/v2.41.0/Git-2.41.0-64-bit.exe", "silent_args": ["/VERYSILENT"], "type": "exe"}
        }
        self.search_aliases = {
            "vscode": "Microsoft.VisualStudioCode",
            "vs code": "Microsoft.VisualStudioCode",
            "visual studio code": "Microsoft.VisualStudioCode",
            "python": "Python.Python.3",
            "openclaw": "openclaw",
            "git": "git"
        }

    def find_package_info(self, app_name: str) -> Optional[Dict]:
        """按应用名定位安装包并应用策略覆盖。"""
        app_name_lower = app_name.lower()
        if app_name_lower in self.local_manifest:
            base_info = self.local_manifest[app_name_lower].copy()
            return self._apply_policy_overrides(app_name_lower, base_info)
        pkg_info = self._search_via_winget(app_name)
        if not pkg_info:
            return None
        return self._apply_policy_overrides(app_name_lower, pkg_info)

    def search_package_info(self, app_name: str) -> Optional[Dict]:
        """通过别名、Winget、多 Provider 二次检索安装包信息。"""
        normalized = app_name.strip().lower()
        candidate_names = [app_name]
        alias_name = self.search_aliases.get(normalized)
        if alias_name and alias_name not in candidate_names:
            candidate_names.append(alias_name)

        for candidate in candidate_names:
            candidate_lower = candidate.lower()
            if candidate_lower in self.local_manifest:
                return self._apply_policy_overrides(candidate_lower, self.local_manifest[candidate_lower].copy())
            pkg_info = self._search_via_winget(candidate)
            if pkg_info:
                return self._apply_policy_overrides(candidate_lower, pkg_info)

        # 本地清单和 Winget 都未命中，尝试其他包管理器
        provider_results = self.registry.search_all(app_name)
        if provider_results:
            best = provider_results[0]
            return {
                "url": None,
                "type": "provider",
                "silent_args": [],
                "provider": best["provider"],
                "app_name": best["app_name"],
                "install_cmd": best.get("install_cmd", "")
            }
        return None

    def _search_via_winget(self, app_name: str) -> Optional[Dict]:
        try:
            result = subprocess.run(["winget", "show", app_name, "--accept-source-agreements"], capture_output=True, text=True, encoding='utf-8', errors='ignore')
            output = result.stdout
            if "未找到" in output or "No package found" in output: return None
            url_match = re.search(r"(?:Installer Url|安装程序 Url):\s*(https?://\S+)", output, re.IGNORECASE)
            type_match = re.search(r"(?:Installer Type|安装程序类型):\s*(\S+)", output, re.IGNORECASE)
            if url_match:
                pkg_type = type_match.group(1).lower() if type_match else "exe"
                silent_args = ["/qn"] if pkg_type == "msi" else ["/S"]
                return {"url": url_match.group(1), "silent_args": silent_args, "type": pkg_type}
            return None
        except Exception:
            return None

    def _apply_policy_overrides(self, app_name: str, pkg_info: Dict) -> Dict:
        """按应用策略覆盖安装包信息。"""
        policy = self.policy_store.get_policy(app_name)
        merged_info = pkg_info.copy()
        merged_info.update(policy)
        return merged_info

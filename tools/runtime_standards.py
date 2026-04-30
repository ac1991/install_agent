import json
import sys
import time
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_LOG_FILE_PATH = Path(__file__).resolve().parents[1] / "logs" / "runtime_events.jsonl"


class Spinner:
    """线程安全的加载动画器，每个 Agent 实例持有一个。"""

    def __init__(self):
        self._active = False
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._active:
            return
        self._active = True
        self._thread = threading.Thread(target=self._pulse, daemon=True)
        self._thread.start()

    def stop(self):
        if not self._active:
            return
        self._active = False
        if self._thread is not None:
            self._thread.join()
        sys.stdout.write("\n")
        sys.stdout.flush()

    def pulse(self):
        sys.stdout.write(".")
        sys.stdout.flush()

    def _pulse(self):
        while self._active:
            time.sleep(0.5)
            if self._active:
                self.pulse()


# 模块级默认 spinner，向后兼容非 OrchestratorAgent 的调用方
_default_spinner = Spinner()

class ErrorCodes:
    """错误码常量集合，统一维护各模块的稳定错误码。"""
    INSTALLER_PACKAGE_NOT_FOUND = "INSTALLER_PACKAGE_NOT_FOUND"
    INSTALLER_PACKAGE_URL_MISSING = "INSTALLER_PACKAGE_URL_MISSING"
    INSTALLER_DOWNLOAD_FAILED = "INSTALLER_DOWNLOAD_FAILED"
    INSTALLER_HASH_MISSING = "INSTALLER_HASH_MISSING"
    INSTALLER_HASH_MISMATCH = "INSTALLER_HASH_MISMATCH"
    INSTALLER_HASH_COMPUTE_FAILED = "INSTALLER_HASH_COMPUTE_FAILED"
    INSTALLER_SIGNATURE_MISSING_POLICY = "INSTALLER_SIGNATURE_MISSING_POLICY"
    INSTALLER_SIGNATURE_UNTRUSTED = "INSTALLER_SIGNATURE_UNTRUSTED"
    INSTALLER_SIGNATURE_CHECK_FAILED = "INSTALLER_SIGNATURE_CHECK_FAILED"
    INSTALLER_PACKAGE_MANAGER_FAILED = "INSTALLER_PACKAGE_MANAGER_FAILED"
    INSTALLER_PACKAGE_MANAGER_VERIFY_FAILED = "INSTALLER_PACKAGE_MANAGER_VERIFY_FAILED"
    INSTALLER_EXECUTION_FAILED = "INSTALLER_EXECUTION_FAILED"
    INSTALLER_VERIFY_FAILED = "INSTALLER_VERIFY_FAILED"
    INSTALLER_VERIFIED = "INSTALLER_VERIFIED"
    ENV_PATH_NOT_FOUND = "ENV_PATH_NOT_FOUND"
    ENV_REGISTRY_WRITE_FAILED = "ENV_REGISTRY_WRITE_FAILED"
    ENV_VERIFY_FAILED = "ENV_VERIFY_FAILED"
    ENV_CONFIG_VERIFIED = "ENV_CONFIG_VERIFIED"
    DEPENDENCY_NOT_FOUND = "DEPENDENCY_NOT_FOUND"
    DEPENDENCY_SATISFIED = "DEPENDENCY_SATISFIED"
    DEPENDENCY_VERSION_TOO_LOW = "DEPENDENCY_VERSION_TOO_LOW"
    UNKNOWN_DEPENDENCY_STRATEGY = "UNKNOWN_DEPENDENCY_STRATEGY"
    CHECK_INSTALLATION_VERIFIED = "CHECK_INSTALLATION_VERIFIED"
    CHECK_INSTALLATION_NOT_FOUND = "CHECK_INSTALLATION_NOT_FOUND"
    CHECK_ENV_VERIFIED = "CHECK_ENV_VERIFIED"
    CHECK_ENV_FAILED = "CHECK_ENV_FAILED"
    CHECK_ENV_PATH_MISMATCH = "CHECK_ENV_PATH_MISMATCH"


@dataclass
class AgentExecutionResult:
    """统一执行结果模型，承载状态、错误码和人类可读信息。"""
    ok: bool
    code: str
    message: str
    details: Optional[Dict[str, Any]] = None

    def to_message(self) -> str:
        """将结果模型转换为标准消息文本。"""
        return build_result_message(self.code, self.message)


def build_result_message(code: str, message: str) -> str:
    """构建标准结果消息，统一包含错误码前缀。"""
    return f"[{code}] {message}"


def _print_human_readable_event(agent: str, event: str, kwargs: dict, spinner: Spinner = None):
    """将结构化事件转换为人类可读的终端输出。"""
    if spinner is None:
        spinner = _default_spinner

    spinner.stop()

    msg = None
    needs_spinner = False

    if event == "task_received":
        msg = f"\n>>> [任务开始] 接收到指令: {kwargs.get('user_instruction')}"
    elif event == "task_parsed":
        action = kwargs.get('action')
        app_name = kwargs.get('app_name')
        action_map = {
            "install_only": "安装",
            "config_only": "配置环境",
            "install_and_config": "安装并配置",
            "uninstall_only": "卸载"
        }
        msg = f">>> [意图解析] 决定执行: {action_map.get(action, action)} | 目标: {app_name}"
    elif event == "uninstall_request_received":
        msg = f">>> [卸载阶段] 正在卸载: {kwargs.get('app_name')} "
        needs_spinner = True
    elif event == "uninstall_skipped_not_exists":
        msg = f">>> [卸载跳过] 系统未安装 {kwargs.get('app_name')}，无需卸载"
    elif event == "uninstall_succeeded":
        msg = f">>> [卸载成功] {kwargs.get('app_name')} 已成功卸载 ({kwargs.get('method')})"
    elif event == "uninstall_failed":
        msg = f">>> [卸载失败] {kwargs.get('app_name')} 卸载出错: {kwargs.get('error')}"
    elif event == "install_request_received":
        msg = f">>> [安装阶段] 正在准备安装: {kwargs.get('app_name')} "
        needs_spinner = True
    elif event == "install_skipped_already_exists":
        msg = f">>> [安装跳过] 系统已存在 {kwargs.get('app_name')}，无需重复安装"
    elif event == "installer_downloaded":
        msg = f">>> [下载完成] 文件已就绪: {kwargs.get('save_path')}"
    elif event == "installer_execution_started":
        msg = f">>> [安装执行] 正在进行静默安装，请耐心等待 "
        needs_spinner = True
    elif event == "installer_hash_verified":
        msg = f">>> [安全校验] 哈希校验通过"
    elif event == "installer_signature_verified":
        msg = f">>> [安全校验] 签名校验通过"
    elif event in ["env_config_started", "route_config_only", "env_config_request_received"]:
        app_name = kwargs.get('app_name')
        if app_name:
            msg = f">>> [配置阶段] 正在配置 {app_name} 的环境变量 "
            needs_spinner = True
    elif event in ["env_config_succeeded", "env_path_added"]:
        msg = f">>> [配置成功] 环境变量已生效"
    elif event == "task_completed":
        msg = f">>> [任务完成] {kwargs.get('message', '执行成功')}\n"
    elif event == "task_terminated":
        msg = f">>> [任务终止] {kwargs.get('message', '执行失败')}\n"
    elif event == "intelligent_search_started":
        msg = f">>> [智能检索] 正在全网搜寻 {kwargs.get('app_name')} 的安装源 "
        needs_spinner = True
    elif event == "fallback_install_started":
        msg = f">>> [备用方案] 正在尝试使用包管理器 ({kwargs.get('strategy')}) 安装 "
        needs_spinner = True
    elif event == "llm_parse_started":
        msg = f">>> [思考中] 大脑正在解析指令 "
        needs_spinner = True

    if msg:
        if needs_spinner:
            sys.stdout.write(msg)
            sys.stdout.flush()
            spinner.start()
        else:
            print(msg)


def log_event(agent: str, event: str, task_id: Optional[str] = None, log_file_path: Optional[str] = None, spinner: Spinner = None, **kwargs: Any) -> None:
    """输出 JSON 结构化日志，便于跨模块追踪与检索。"""
    payload: Dict[str, Any] = {"agent": agent, "event": event}
    if task_id:
        payload["task_id"] = task_id
    payload.update(kwargs)
    json_line = json.dumps(payload, ensure_ascii=False)

    _print_human_readable_event(agent, event, kwargs, spinner=spinner)

    _append_log_line(json_line, log_file_path=log_file_path)


def read_events_by_task_id(task_id: str, log_file_path: Optional[str] = None, limit: int = 200) -> list:
    """按 task_id 从结构化日志中检索事件。"""
    path = _resolve_log_path(log_file_path)
    if not path.exists():
        return []
    results = []
    with path.open("r", encoding="utf-8") as file_obj:
        for line in file_obj:
            content = line.strip()
            if not content:
                continue
            try:
                payload = json.loads(content)
            except json.JSONDecodeError:
                continue
            if payload.get("task_id") == task_id:
                results.append(payload)
            if len(results) >= limit:
                break
    return results


def _append_log_line(json_line: str, log_file_path: Optional[str] = None) -> None:
    """将结构化日志追加写入 JSONL 文件。"""
    path = _resolve_log_path(log_file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file_obj:
        file_obj.write(json_line + "\n")


def _resolve_log_path(log_file_path: Optional[str] = None) -> Path:
    """解析日志落盘路径。"""
    if log_file_path:
        return Path(log_file_path)
    return DEFAULT_LOG_FILE_PATH

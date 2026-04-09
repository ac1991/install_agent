import os
import subprocess
import winreg
import ctypes
import shlex
from dataclasses import dataclass
from typing import List, Optional, Sequence, Union

@dataclass
class CommandResult:
    """命令执行结果对象，统一承载执行状态、输出与退出码。"""
    success: bool
    stdout: str
    stderr: str
    returncode: int

@dataclass
class InstallExecutionResult:
    """安装执行结果对象，统一承载安装阶段状态、退出码与错误信息。"""
    success: bool
    returncode: int
    message: str

class LocalCommandExecutor:
    """本地命令执行器，用于检测环境"""
    def run_command(self, cmd: Union[str, Sequence[str]], timeout: int = 180) -> CommandResult:
        """安全执行本地命令，返回结构化结果。"""
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            command = self._normalize_command(cmd)
            
            # 使用 shell=True 来支持带管道、重定向、或者 winget 等环境变量命令，并解决 gbk 解码错误
            result = subprocess.run(
                cmd if isinstance(cmd, str) else " ".join(command), 
                shell=True, 
                capture_output=True, 
                startupinfo=startupinfo,
                timeout=timeout
            )
            
            # 兼容终端的各种编码
            stdout_str = result.stdout.decode('utf-8', errors='ignore').strip() if result.stdout else ""
            stderr_str = result.stderr.decode('utf-8', errors='ignore').strip() if result.stderr else ""
            
            return CommandResult(
                success=result.returncode == 0,
                stdout=stdout_str,
                stderr=stderr_str,
                returncode=result.returncode
            )
        except subprocess.TimeoutExpired as e:
            return CommandResult(success=False, stdout="", stderr="命令执行超时", returncode=-1)
        except Exception as e:
            return CommandResult(success=False, stdout="", stderr=str(e), returncode=-1)

    def run_command_and_get_output(self, cmd: str) -> Optional[str]:
        """兼容旧接口，仅在成功时返回标准输出。"""
        result = self.run_command(cmd)
        if not result.success:
            return None
        return result.stdout

    def _normalize_command(self, cmd: Union[str, Sequence[str]]) -> List[str]:
        """将字符串或序列命令统一规范为参数列表。"""
        if isinstance(cmd, str):
            return shlex.split(cmd, posix=False)
        return list(cmd)

class UACInstaller:
    """底层安装器 (含 UAC 提权)"""
    def install(self, file_path: str, silent_args: List[str]) -> InstallExecutionResult:
        """执行提权安装并返回结构化结果。"""
        if not ctypes.windll.shell32.IsUserAnAdmin():
            args_str = " ".join(silent_args)
            result = ctypes.windll.shell32.ShellExecuteW(None, "runas", file_path, args_str, None, 1)
            if result > 32:
                return InstallExecutionResult(success=True, returncode=0, message="已触发 UAC 提权安装")
            return InstallExecutionResult(success=False, returncode=int(result), message="UAC 提权触发失败")

        try:
            completed = subprocess.run([file_path] + silent_args, capture_output=True, text=True)
            return InstallExecutionResult(
                success=completed.returncode == 0,
                returncode=completed.returncode,
                message=completed.stderr.strip() if completed.stderr else ""
            )
        except Exception as e:
            return InstallExecutionResult(success=False, returncode=-1, message=str(e))

class LocalAppFinder:
    """本地注册表扫描器"""
    def find_path(self, app_name: str) -> Optional[str]:
        registry_paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
        ]
        for hkey, sub_path in registry_paths:
            try:
                key = winreg.OpenKey(hkey, sub_path, 0, winreg.KEY_READ)
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        subkey = winreg.OpenKey(key, winreg.EnumKey(key, i))
                        display_name, _ = winreg.QueryValueEx(subkey, "DisplayName")
                        if app_name.lower() in display_name.lower():
                            try:
                                install_loc, _ = winreg.QueryValueEx(subkey, "InstallLocation")
                                if install_loc and os.path.exists(install_loc): return install_loc
                            except Exception: pass
                    except Exception: continue
            except Exception: continue
        return None

class SystemEnvEditor:
    """注册表环境变量编辑器"""
    def append_path(self, new_dir: str) -> bool:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_ALL_ACCESS)
            try: current_path, _ = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError: current_path = ""
            
            if new_dir not in current_path:
                updated_path = f"{current_path};{new_dir}" if current_path else new_dir
                winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, updated_path)
                
                check_val, _ = winreg.QueryValueEx(key, "Path")
                if new_dir not in check_val:
                    print(f"[工具] 严重错误：注册表写入后回读验证失败！")
                    return False
                
                print(f"[工具] 注册表写入成功，正在发送广播消息...")
                ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(ctypes.c_ulong()))
                return True
            return True
        except Exception as e: 
            print(f"[工具] 环境变量操作异常: {e}")
            return False

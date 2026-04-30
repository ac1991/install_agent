import json
import os
import re
import time
import urllib.request
import urllib.error
from typing import Optional, Dict, Tuple
from tools.runtime_standards import log_event

class LLMParser:
    """大语言模型意图解析器。负责将自然语言拆解为结构化任务。"""

    def __init__(
        self,
        api_key: str = None,
        model: str = None,
        api_url: str = None,
        timeout_sec: int = 20
    ):
        self.api_key = api_key or os.getenv("MINIMAX_API_KEY")
        self.model = model or os.getenv("MINIMAX_MODEL", "MiniMax-M2.7")
        self.api_url = api_url or os.getenv("MINIMAX_API_URL", "https://api.minimaxi.com/anthropic/v1/messages")
        self.timeout_sec = timeout_sec

    def parse_instruction(self, user_instruction: str, chat_history: list = None, external_context: str = None, memory_context: dict = None) -> Optional[Dict]:
        """解析指令，支持传入外部上下文（如搜索结果）和记忆上下文（如历史经验、偏好）。"""
        print(f"\n[主管-大脑] 正在解析用户意图: '{user_instruction}'...")
        log_event("LLMParser", "llm_parse_started", provider="minimax", has_api_key=bool(self.api_key), model=self.model)
        cloud_result, reason = self._parse_by_minimax(user_instruction, chat_history, external_context, memory_context)
        if cloud_result is not None:
            log_event(
                "LLMParser",
                "llm_parse_succeeded",
                source="minimax",
                action=cloud_result.get("action"),
                app_name=cloud_result.get("app_name")
            )
            return cloud_result
        log_event("LLMParser", "llm_parse_fallback", source="rules", reason=reason)
        rule_result = self._parse_by_rules(user_instruction)
        if rule_result is not None:
            log_event(
                "LLMParser",
                "llm_parse_succeeded",
                source="rules",
                action=rule_result.get("action"),
                app_name=rule_result.get("app_name")
            )
        else:
            log_event("LLMParser", "llm_parse_failed", source="rules")
        return rule_result

    def _parse_by_minimax(self, user_instruction: str, chat_history: list = None, external_context: str = None, memory_context: dict = None) -> Tuple[Optional[Dict], str]:
        """调用 MiniMax 解析意图，支持传入历史对话、外部上下文和记忆上下文实现重试。"""
        if not self.api_key:
            return None, "missing_api_key"
        
        messages = chat_history if chat_history else []
        if not chat_history:
            content = user_instruction
            if external_context:
                content = f"以下是我为你准备的相关软件背景信息：\n{external_context}\n\n根据以上信息，请解析用户指令：'{user_instruction}'"
                
            messages.append({
                "role": "user",
                "content": content
            })
            
        import platform
        os_name = platform.system()
        
        system_prompt = (
            f"你是安装任务高级规划师。当前用户操作系统是 {os_name}。\n"
            "\n"
            "## 你的任务\n"
            "解析用户意图，规划出执行步骤。仅输出 JSON，不要输出任何解释。\n"
            "\n"
            "## JSON 结构\n"
            '{{"action":"install_only|install_and_config|config_only|uninstall_only",'
            '"app_name":"软件名","env_path":"","verify_cmd":"验证命令如node -v",'
            '"steps":[{{"step_name":"步骤描述","agent":"CheckerAgent|InstallerAgent|EnvConfigAgent","command_or_action":"具体命令"}}]}}\n'
            "\n"
            "## Agent 能力说明\n"
            "- CheckerAgent: 检查软件是否已安装、版本是否满足要求。命令示例: git --version, node -v\n"
            "- InstallerAgent: 通过包管理器(Winget/Chocolatey/Scoop/npm/pip)安装软件，或从URL下载安装包\n"
            "- EnvConfigAgent: 配置环境变量 PATH\n"
            "\n"
            "## 拼写纠错\n"
            "用户可能拼错软件名。你必须自动纠正常见拼写错误：\n"
            "- 重复字母: hermess→hermes, nodee→node, vscodde→vscode\n"
            "- 连字符: hermess-agent→hermes-agent, visual-studio-code→vscode\n"
            "- 大小写: 统一转为小写或用标准名\n"
            "- 根据上下文推断：如果搜索结果显示'未找到'但某相似名存在，在 app_name 中使用纠正后的名称\n"
            "\n"
            "## 规划原则\n"
            "1. 第一步必须用 CheckerAgent 检查软件是否已安装\n"
            "2. 如果已安装则跳过安装步骤，直接进入配置(如有需要)\n"
            "3. InstallerAgent 的命令应使用 winget/choco/scoop/npm/pip 等包管理器\n"
            "4. 如果外部搜索结果显示该软件不是标准包，且重试多次仍失败，应返回 action='config_only' 而非盲目重试安装\n"
            "5. 步骤不要超过 3 个，保持简洁"
        )
        
        if memory_context:
            prefs = memory_context.get("preferences", {})
            exp = memory_context.get("experience", {})
            if prefs or exp:
                mem_str = "\n\n【长期记忆信息】\n"
                if prefs:
                    mem_str += f"用户偏好: {json.dumps(prefs, ensure_ascii=False)}\n"
                if exp:
                    mem_str += f"针对该软件的历史成功经验: {json.dumps(exp, ensure_ascii=False)}\n"
                system_prompt += f"{mem_str}\n请务必参考以上记忆信息进行规划，特别是必须遵循用户的偏好设置，如果存在历史经验，请优先复用历史经验中的安装步骤和参数。"
                
        if external_context:
            system_prompt += "\n重要：如果提供了外部上下文信息，请结合上下文和记忆信息进行规划。"
            
        payload = {
            "model": self.model,
            "max_tokens": 1500,
            "system": system_prompt,
            "messages": messages
        }
        request = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json"
            },
            method="POST"
        )
        last_error = None
        for attempt in range(3):
            try:
                log_event("LLMParser", "llm_api_called", provider="minimax", api_url=self.api_url, model=self.model, attempt=attempt + 1)
                with urllib.request.urlopen(request, timeout=self.timeout_sec) as response:
                    body = response.read().decode("utf-8")
                result = json.loads(body)
                content_blocks = result.get("content", [])
                content = ""
                for block in content_blocks:
                    if block.get("type") == "text":
                        content = block.get("text", "")
                        break
                parsed_json = self._extract_json_object(content)
                log_event("LLMParser", "llm_api_response", provider="minimax", raw_content=content, parsed_json=parsed_json)
                if not parsed_json:
                    return None, "invalid_json_output"
                action = parsed_json.get("action")
                app_name = parsed_json.get("app_name")
                if action not in {"config_only", "install_only", "install_and_config", "uninstall_only"} or not app_name:
                    return None, "invalid_schema"
                if "verify_cmd" not in parsed_json:
                    parsed_json["verify_cmd"] = ""
                return {
                    "action": parsed_json.get("action"),
                    "app_name": parsed_json.get("app_name"),
                    "env_path": parsed_json.get("env_path", ""),
                    "verify_cmd": parsed_json.get("verify_cmd", ""),
                    "steps": parsed_json.get("steps", [])
                }, "ok"
            except urllib.error.HTTPError as e:
                error_body = e.read().decode("utf-8")
                log_event("LLMParser", "llm_api_failed", provider="minimax", error=str(e), detail=error_body)
                return None, "request_failed"
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_error = e
                if attempt < 2:
                    delay = (attempt + 1) * 1.0
                    log_event("LLMParser", "llm_api_retry", provider="minimax", attempt=attempt + 1, delay=delay)
                    time.sleep(delay)
            except Exception as e:
                log_event("LLMParser", "llm_api_failed", provider="minimax", error=str(e))
                return None, "request_failed"

        log_event("LLMParser", "llm_api_failed", provider="minimax", error=str(last_error))
        return None, "request_failed"

    def _extract_json_object(self, text: str) -> Optional[Dict]:
        """从模型文本中提取第一个 JSON 对象。"""
        if not text:
            return None
        stripped = text.strip()
        try:
            loaded = json.loads(stripped)
            return loaded if isinstance(loaded, dict) else None
        except Exception:
            pass
        match = re.search(r"\{[\s\S]*\}", stripped)
        if not match:
            return None
        try:
            loaded = json.loads(match.group(0))
            return loaded if isinstance(loaded, dict) else None
        except Exception:
            return None

    def _parse_by_rules(self, user_instruction: str) -> Optional[Dict]:
        """本地规则回退解析。"""
        user_instruction_lower = user_instruction.lower()

        if "卸载" in user_instruction_lower or "删除" in user_instruction_lower or "uninstall" in user_instruction_lower:
            target_app = "OpenClaw" if "openclaw" in user_instruction_lower else "python" if "python" in user_instruction_lower else "unknown"
            return {"action": "uninstall_only", "app_name": target_app, "steps": []}
        elif "配" in user_instruction_lower and "环境" in user_instruction_lower and ("已装" in user_instruction_lower or "现有" in user_instruction_lower or "帮我把" in user_instruction_lower):
            target_app = "python" if "python" in user_instruction_lower else "git" if "git" in user_instruction_lower else "unknown"
            return {"action": "config_only", "app_name": target_app, "steps": []}
        elif "openclaw" in user_instruction_lower:
            # 模拟用户要求安装一个有依赖的软件
            return {"action": "install_only", "app_name": "OpenClaw", "env_path": "", "steps": []}
        elif "python" in user_instruction_lower:
            return {"action": "install_and_config", "app_name": "Python.Python.3", "env_path": r"C:\Python310", "steps": []}
        elif "vscode" in user_instruction_lower or "vs code" in user_instruction_lower:
            return {"action": "install_only", "app_name": "Microsoft.VisualStudioCode", "env_path": "", "steps": []}
        else:
            print("[主管-大脑] 抱歉，未能理解意图。")
            return None

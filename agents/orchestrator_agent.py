import uuid
import json
from tools.runtime_standards import log_event, Spinner
from tools.llm_parser import LLMParser
from tools.package_locator import DependencyKnowledgeBase
from tools.package_providers import ProviderRegistry
from tools.search_agent import SearchAgent
from tools.memory_manager import MemoryManager
from tools.doc_provider import get_doc
from agents.checker_agent import CheckerAgent
from agents.installer_agent import InstallerAgent
from agents.env_config_agent import EnvConfigAgent

class OrchestratorAgent:
    """
    【主管 Agent】：充当大脑和调度器。
    解析用户意图，处理依赖关系，并决定如何协同各个子 Agent。
    """
    def __init__(self):
        self.registry = ProviderRegistry.create_default()
        self.llm = LLMParser()
        self.knowledge_base = DependencyKnowledgeBase(llm_parser=self.llm)
        self.checker_agent = CheckerAgent()
        self.installer_agent = InstallerAgent(checker=self.checker_agent, llm_parser=self.llm, registry=self.registry)
        self.env_agent = EnvConfigAgent(checker=self.checker_agent)
        self.search_agent = SearchAgent()
        self.spinner = Spinner()

    def _log(self, agent: str, event: str, **kwargs):
        log_event(agent, event, spinner=self.spinner, **kwargs)

    def _show_doc(self, app_name: str):
        """安装完成后根据系统语言推荐官方使用文档。"""
        if not app_name:
            return
        doc = get_doc(app_name)
        if doc:
            print(doc)

    def _check_is_installed(self, app_name: str, verify_cmd: str = None) -> bool:
        """全局判断应用是否已安装"""
        pre_check = self.installer_agent.checker.verify_installation(app_name)
        if pre_check.ok:
            return True
            
        app_name_lower = app_name.lower()
        strategy_map = {
            "openclaw": {"verify_cmd": "openclaw --version"}
        }
        matched_verify_cmd = verify_cmd if verify_cmd else None
        if not matched_verify_cmd:
            for key, config in strategy_map.items():
                if key in app_name_lower:
                    matched_verify_cmd = config["verify_cmd"]
                    break
                    
        if matched_verify_cmd:
            if self.installer_agent.executor.run_command(matched_verify_cmd).success:
                return True
                
        return False

    def process(self, user_instruction: str):
        """接收用户指令，获取 LLM 规划的执行步骤，并编排动态重试闭环。"""
        task_id = str(uuid.uuid4())[:8]
        memory_manager = MemoryManager(task_id=task_id)
        self._log("OrchestratorAgent", "task_received", task_id=task_id, user_instruction=user_instruction)
        
        chat_history = [
            {"role": "user", "content": user_instruction}
        ]
        
        max_retries = 3
        current_retry = 0
        external_context = None
        
        # 获取用户偏好，并尝试根据指令猜测可能的 app_name 来检索经验
        prefs = memory_manager.long_term.get_preferences()
        memory_context = {"preferences": prefs, "experience": None}
        
        while current_retry <= max_retries:
            # 只有在初次规划且没有历史时，才考虑注入外部搜索上下文
            if current_retry == 0 and not external_context:
                # 简单试探：直接使用用户原始指令的关键名词进行搜索
                # 优先将用户的指令传给 SearchAgent，让它去网上确认一下到底是个啥软件
                search_result = self.search_agent.search_app_info(user_instruction)
                if search_result:
                    external_context = f"来源: {search_result['source']}\n内容:\n{search_result['raw_info']}"
                    self._log("OrchestratorAgent", "context_injected", task_id=task_id, source=search_result["source"])
                        
            task = self.llm.parse_instruction(user_instruction, chat_history, external_context, memory_context)
            if not task:
                self._log("OrchestratorAgent", "task_parse_failed", task_id=task_id)
                return
                
            action = task.get("action")
            app_name = task.get("app_name")
            env_path = task.get("env_path")
            verify_cmd = task.get("verify_cmd")
            steps = task.get("steps", [])
            
            # 初次解析出 app_name 后，尝试检索经验并放入下次请求（如果有的话）
            if current_retry == 0 and app_name and not memory_context["experience"]:
                exp = memory_manager.long_term.retrieve_experience(app_name)
                if exp:
                    memory_context["experience"] = exp
                    self._log("OrchestratorAgent", "experience_retrieved", task_id=task_id, app_name=app_name)
                    # 也可以选择再请求一次 LLM，不过这里先放到 memory_context 中，后续重试可用
            
            self._log("OrchestratorAgent", "task_parsed", task_id=task_id, action=action, app_name=app_name, verify_cmd=verify_cmd, step_count=len(steps))
            
            is_installed = self._check_is_installed(app_name, verify_cmd)
            
            if is_installed:
                if action == "install_only":
                    self._log("InstallerAgent", "install_skipped_already_exists", task_id=task_id, app_name=app_name)
                    self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, message=f"检测到系统已安装 {app_name}，自动跳过安装")
                    self._show_doc(app_name)
                    return
                elif action == "install_and_config":
                    self._log("InstallerAgent", "install_skipped_already_exists", task_id=task_id, app_name=app_name)
                    if steps:
                        steps = [s for s in steps if s.get("agent") != "InstallerAgent"]
            else:
                if action == "uninstall_only":
                    self._log("InstallerAgent", "uninstall_skipped_not_exists", task_id=task_id, app_name=app_name)
                    self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, message=f"检测到系统未安装 {app_name}，无需卸载")
                    return
                elif action == "config_only":
                    self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False, message=f"检测到系统未安装 {app_name}，无法进行环境配置，请先安装该软件")
                    return
            
            if not steps:
                # 兼容旧版本的执行逻辑，如果没有生成 steps，回退到原有的硬编码流程
                self._log("OrchestratorAgent", "legacy_fallback_execution", task_id=task_id)
                self._legacy_process(task_id, action, app_name, env_path, verify_cmd, is_installed)
                return
                
            # 如果意图是卸载，且没有被明确规划给 InstallerAgent 卸载步骤，则直接触发内置的卸载策略
            if action == "uninstall_only" and not any("uninstall" in str(s.get("command_or_action", "")).lower() for s in steps):
                self._log("OrchestratorAgent", "direct_uninstall_execution", task_id=task_id, app_name=app_name)
                res = self.installer_agent.uninstall(app_name, task_id=task_id)
                if res.ok:
                    self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, message=res.message)
                else:
                    self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False, message=res.message)
                return
            
            # 按 LLM 生成的步骤动态执行
            all_steps_success = True
            for i, step in enumerate(steps):
                step_name = step.get("step_name", f"Step-{i}")
                agent_name = step.get("agent")
                command = step.get("command_or_action")
                
                self._log("OrchestratorAgent", "step_started", task_id=task_id, step_index=i, step_name=step_name, exec_agent=agent_name)
                
                step_ok = False
                step_error_msg = ""
                
                # 根据 agent_name 分发给不同的子 Agent
                if agent_name == "CheckerAgent":
                    # 尝试把 command 当做普通的 shell 命令执行，如果没有具体 shell，则走老逻辑
                    if command and any(cmd in command.lower() for cmd in ['--', '-v', 'version', '检查']):
                        if 'git' in command.lower() and ('--version' in command.lower() or '-v' in command.lower()):
                            res = self.installer_agent.executor.run_command("git --version")
                            # 如果是要检查本地是否已经安装了 git，如果没安装，应该告诉大模型继续下一步，而不是报错重试
                            step_ok = True  # CheckerAgent 的验证操作永远视为执行成功，只是结果作为下一个 context
                            if res.success:
                                step_error_msg = f"检测到本地已安装: {res.stdout}，您可以跳过安装步骤。"
                            else:
                                step_error_msg = "检测到本地未安装，请继续执行安装步骤。"
                        else:
                            res = self.checker_agent.check_dependency(app_name, "0.0.0")
                            step_ok = res.ok
                            step_error_msg = res.message if not res.ok else ""
                    else:
                        res = self.checker_agent.check_dependency(app_name, "0.0.0")
                        step_ok = res.ok
                        step_error_msg = res.message if not res.ok else ""
                elif agent_name == "InstallerAgent":
                    # 预检逻辑已在外部统一处理，此处直接执行
                    if command and "winget" in command.lower():
                        # 执行 winget 命令前，清洗掉可能附带的解释性中文
                        clean_cmd = command
                        if "执行 " in clean_cmd:
                            clean_cmd = clean_cmd.replace("执行 ", "")
                        if "运行 " in clean_cmd:
                            clean_cmd = clean_cmd.replace("运行 ", "")
                            
                        # 执行 winget 命令，确保输出不会因为编码问题崩溃
                        res = self.installer_agent.executor.run_command(clean_cmd)
                        # winget 的退出码 0 表示成功，或者输出中包含 "成功"、"Successfully" 等字样
                        step_ok = res.success or "成功" in str(res.stdout) or "Successfully" in str(res.stdout)
                        step_error_msg = res.stderr or str(res.stdout) or "Winget 执行失败"
                    elif command and "uninstall" in command.lower():
                        res = self.installer_agent.uninstall(app_name, task_id=task_id)
                        step_ok = res.ok
                        step_error_msg = res.message if not res.ok else ""
                    else:
                        if action == "uninstall_only":
                            res = self.installer_agent.uninstall(app_name, task_id=task_id)
                            step_ok = res.ok
                            step_error_msg = res.message if not res.ok else ""
                        else:
                            res = self.installer_agent.execute(app_name, task_id=task_id)
                            step_ok = res.ok
                            step_error_msg = res.to_message() if not res.ok else ""
                elif agent_name == "EnvConfigAgent":
                    if action == "uninstall_only":
                        step_ok = True
                        step_error_msg = "卸载流程无需配置环境"
                    elif command and "git config" in command.lower():
                        res1 = self.installer_agent.executor.run_command("git config --global user.name 'Your Name'")
                        res2 = self.installer_agent.executor.run_command("git config --global user.email 'your.email@example.com'")
                        step_ok = res1.success and res2.success
                        step_error_msg = (res1.stderr or res2.stderr) or "Git 配置失败"
                    else:
                        res = self.env_agent.execute(app_name, explicit_path=env_path, task_id=task_id)
                        step_ok = res.ok
                        step_error_msg = res.to_message() if not res.ok else ""
                else:
                    step_error_msg = f"未知的执行 Agent: {agent_name}"
                
                if step_ok:
                    self._log("OrchestratorAgent", "step_succeeded", task_id=task_id, step_index=i, step_name=step_name, detail=step_error_msg)
                    # 如果是 CheckerAgent 的结果，作为下一个步骤的上下文
                    if agent_name == "CheckerAgent" and step_error_msg:
                        chat_history.append({
                            "role": "user",
                            "content": f"步骤 '{step_name}' 的执行结果为: {step_error_msg}。请根据此结果判断是否需要跳过某些后续步骤。"
                        })
                else:
                    self._log("OrchestratorAgent", "step_failed", task_id=task_id, step_index=i, step_name=step_name, error=step_error_msg)
                    all_steps_success = False
                    
                    # 失败后，如果之前没有 external_context，在重试前尝试深度搜索
                    if not external_context:
                        search_result = self.search_agent.search_app_info(app_name)
                        if search_result:
                            external_context = f"来源: {search_result['source']}\n内容:\n{search_result['raw_info']}"
                            self._log("OrchestratorAgent", "context_injected_on_retry", task_id=task_id, source=search_result["source"])
                    
                    # 将失败原因加入聊天记录，准备下一次大模型重试
                    chat_history.append({
                        "role": "assistant",
                        "content": json.dumps(task, ensure_ascii=False)
                    })
                    
                    retry_prompt = (
                        f"执行步骤 '{step_name}' 失败。\n"
                        f"失败原因: {step_error_msg}\n"
                    )
                    if external_context:
                        retry_prompt += f"\n已尝试的搜索信息:\n{external_context}\n"
                    retry_prompt += (
                        "\n请分析原因并重新规划。"
                        "如果错误表明该软件在所有包管理器中都不存在(如404、未找到)，"
                        "则不要再生成 InstallerAgent 步骤，改为用 CheckerAgent 确认状态后返回 action='config_only' 结束任务。"
                        "仅输出修正后的 JSON，不要解释。"
                    )
                        
                    chat_history.append({
                        "role": "user",
                        "content": retry_prompt
                    })
                    break # 跳出当前步骤循环，进入大模型重试循环
            
            if all_steps_success:
                # 安装类操作需最终验证：步骤可能全通过但实际未安装
                if action in ("install_only", "install_and_config") and not self._check_is_installed(app_name, verify_cmd):
                    extra = ""
                    if external_context:
                        first_line = external_context.split("\n")[0] if external_context else ""
                        extra = f"。搜索线索: {first_line}"
                    self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False,
                              message=f"所有步骤已执行但验证失败：系统中未检测到 {app_name}，安装可能未生效{extra}")
                    self._show_doc(app_name)
                    return

                self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, retry_count=current_retry)
                self._show_doc(app_name)
                # 任务成功结束，巩固经验记忆
                if steps and current_retry > 0:
                    # 如果经过重试才成功，或者是复杂步骤，固化为经验
                    memory_manager.consolidate_memory(app_name, steps)
                    self._log("OrchestratorAgent", "memory_consolidated", task_id=task_id, app_name=app_name)
                return
            
            current_retry += 1
            self._log("OrchestratorAgent", "task_retry_triggered", task_id=task_id, current_retry=current_retry)
            
        self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False, message="达到最大重试次数")

    def _legacy_process(self, task_id: str, action: str, app_name: str, env_path: str, verify_cmd: str = None, is_installed: bool = False):
        """兼容旧版无步骤的硬编码执行流程"""

        if action in ["install_only", "install_and_config"]:
            if is_installed:
                self._log("OrchestratorAgent", "no_dependencies", task_id=task_id, app_name=app_name)
            else:
                dependencies = self.knowledge_base.get_dependencies(app_name)
                if dependencies:
                    self._log("OrchestratorAgent", "dependencies_found", task_id=task_id, app_name=app_name, dependency_count=len(dependencies))
                    for dep in dependencies:
                        dep_name = dep["app_name"]
                        min_ver = dep["min_version"]
                        
                        check_result = self.checker_agent.check_dependency(dep_name, min_ver)
                        self._log("OrchestratorAgent", "dependency_checked", task_id=task_id, dependency=dep_name, code=check_result.code, ok=check_result.ok)
                        
                        if not check_result.ok:
                            self._log("OrchestratorAgent", "dependency_install_started", task_id=task_id, dependency=dep_name)
                            install_result = self.installer_agent.execute(dep_name, task_id=task_id)
                            if not install_result.ok:
                                self._log("OrchestratorAgent", "dependency_install_failed", task_id=task_id, dependency=dep_name, message=install_result.to_message())
                                return
                            self._log("OrchestratorAgent", "dependency_install_succeeded", task_id=task_id, dependency=dep_name)
                else:
                    self._log("OrchestratorAgent", "no_dependencies", task_id=task_id, app_name=app_name)

        if action == "config_only":
            self._log("OrchestratorAgent", "route_config_only", task_id=task_id, app_name=app_name)
            if not is_installed:
                self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False, message=f"检测到系统未安装 {app_name}，无法进行环境配置")
                return
            env_result = self.env_agent.execute(app_name, task_id=task_id)
            self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=env_result.ok, message=env_result.to_message())
            if env_result.ok:
                self._show_doc(app_name)

        elif action == "install_only":
            self._log("OrchestratorAgent", "route_install_only", task_id=task_id, app_name=app_name)
            
            if is_installed:
                self._log("InstallerAgent", "install_skipped_already_exists", task_id=task_id, app_name=app_name)
                self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, message=f"检测到系统已安装 {app_name}，自动跳过安装")
                self._show_doc(app_name)
                return

            install_result = self.installer_agent.execute(app_name, task_id=task_id)
            self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=install_result.ok, message=install_result.to_message())
            if install_result.ok:
                self._show_doc(app_name)

        elif action == "install_and_config":
            self._log("OrchestratorAgent", "route_install_and_config", task_id=task_id, app_name=app_name)
            
            if is_installed:
                self._log("InstallerAgent", "install_skipped_already_exists", task_id=task_id, app_name=app_name)
                skip_install = True
            else:
                skip_install = False
            
            if not skip_install:
                install_result = self.installer_agent.execute(app_name, task_id=task_id)
                if not install_result.ok:
                    self._log("OrchestratorAgent", "task_terminated", task_id=task_id, success=False, message=install_result.to_message())
                    return
                
            env_result = self.env_agent.execute(app_name, explicit_path=env_path, task_id=task_id)
            self._log(
                "OrchestratorAgent",
                "task_completed",
                task_id=task_id,
                success=env_result.ok,
                install_message="安装跳过" if skip_install else install_result.to_message(),
                env_message=env_result.to_message()
            )
            if env_result.ok:
                self._show_doc(app_name)

        elif action == "uninstall_only":
            self._log("OrchestratorAgent", "route_uninstall_only", task_id=task_id, app_name=app_name)
            if not is_installed:
                self._log("InstallerAgent", "uninstall_skipped_not_exists", task_id=task_id, app_name=app_name)
                self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=True, message=f"检测到系统未安装 {app_name}，无需卸载")
                return
            uninstall_result = self.installer_agent.uninstall(app_name, task_id=task_id)
            self._log("OrchestratorAgent", "task_completed", task_id=task_id, success=uninstall_result.ok, message=uninstall_result.message)

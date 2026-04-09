import sys
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from agents.orchestrator_agent import OrchestratorAgent

def main():
    chief = OrchestratorAgent()
    
    print("\n" + "*"*50)
    print(" 智能安装与配置助理 (Installer Agent) 已启动")
    print("*"*50)

    if len(sys.argv) > 1:
        instruction = " ".join(sys.argv[1:]).strip()
        if instruction:
            chief.process(instruction)
        return

    print("请输入自然语言指令，输入 exit/quit/退出 可结束。")
    while True:
        try:
            instruction = input("\n>>> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            break

        if not instruction:
            continue
        if instruction.lower() in {"exit", "quit", "q"} or instruction == "退出":
            print("已退出。")
            break
        chief.process(instruction)

if __name__ == "__main__":
    main()

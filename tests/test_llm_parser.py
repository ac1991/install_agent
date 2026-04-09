import json
import unittest
from unittest.mock import MagicMock, patch

from tools.llm_parser import LLMParser


class LLMParserTestCase(unittest.TestCase):
    """LLM解析器测试集合，覆盖 MiniMax 接入与规则回退行为。"""

    def test_parse_instruction_fallback_rules_without_api_key(self):
        """未配置 API Key 时应回退到本地规则。"""
        parser = LLMParser(api_key=None)
        with patch("tools.llm_parser.log_event") as mock_log_event:
            result = parser.parse_instruction("我已经装了 Git，帮我把它配置到环境变量里")
            self.assertIsNotNone(result)
            self.assertEqual(result.get("action"), "config_only")
            self.assertEqual(result.get("app_name"), "git")
            self.assertTrue(any(call.args[1] == "llm_parse_fallback" for call in mock_log_event.call_args_list))

    @patch("tools.llm_parser.urllib.request.urlopen")
    def test_parse_instruction_by_minimax(self, mock_urlopen):
        """MiniMax 返回合法 JSON 时应采用云端解析结果。"""
        parser = LLMParser(api_key="test_key", model="MiniMax-M2.7")
        response_payload = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps({
                        "action": "install_only",
                        "app_name": "Microsoft.VisualStudioCode",
                        "env_path": "",
                        "steps": [{"step_name": "安装VSCode", "agent": "InstallerAgent", "command_or_action": "install"}]
                    }, ensure_ascii=False)
                }
            ]
        }
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(response_payload, ensure_ascii=False).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with patch("tools.llm_parser.log_event") as mock_log_event:
            result = parser.parse_instruction("帮我安装 VS Code")
            self.assertIsNotNone(result)
            self.assertEqual(result.get("action"), "install_only")
            self.assertEqual(result.get("app_name"), "Microsoft.VisualStudioCode")
            self.assertEqual(len(result.get("steps", [])), 1)
            self.assertTrue(any(call.args[1] == "llm_api_called" for call in mock_log_event.call_args_list))
            self.assertTrue(any(call.args[1] == "llm_parse_succeeded" and call.kwargs.get("source") == "minimax" for call in mock_log_event.call_args_list))

    @patch("tools.llm_parser.urllib.request.urlopen")
    def test_parse_instruction_fallback_when_minimax_invalid(self, mock_urlopen):
        """MiniMax 返回无效结构时应回退本地规则。"""
        parser = LLMParser(api_key="test_key")
        response_payload = {"content": [{"type": "text", "text": "not json"}]}
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(response_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        result = parser.parse_instruction("我想装一个 openclaw")
        self.assertIsNotNone(result)
        self.assertEqual(result.get("action"), "install_only")
        self.assertEqual(result.get("app_name"), "OpenClaw")


if __name__ == "__main__":
    unittest.main()

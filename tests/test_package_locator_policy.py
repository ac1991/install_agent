import json
import hashlib
import hmac
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools.package_locator import PackageLocator
from tools.policy_store import InstallPolicyStore


class PackageLocatorPolicyTestCase(unittest.TestCase):
    """包定位策略测试集合，覆盖策略读取和定位覆盖行为。"""

    def test_policy_store_reads_policy_file(self):
        """策略中心应可读取策略文件并按应用返回配置。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"git": {"hash_required": True, "signature_required": True}}, file_obj)
            store = InstallPolicyStore(policy_file_path=file_path)
            policy = store.get_policy("git")
            self.assertTrue(policy.get("hash_required"))
            self.assertTrue(policy.get("signature_required"))

    def test_find_package_info_applies_policy_overrides(self):
        """定位结果应应用策略覆盖字段。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"git": {"hash_required": True, "signature_required": True, "sha256": "abc"}}, file_obj)
            locator = PackageLocator(policy_store=InstallPolicyStore(policy_file_path=file_path))
            pkg_info = locator.find_package_info("git")
            self.assertTrue(pkg_info.get("hash_required"))
            self.assertTrue(pkg_info.get("signature_required"))
            self.assertEqual(pkg_info.get("sha256"), "abc")

    def test_policy_store_reads_versioned_schema(self):
        """策略中心应支持分环境版本化配置读取。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            data = {
                "version": "1.0",
                "default_policy": {"hash_required": False, "signature_required": False},
                "environments": {
                    "prod": {
                        "default_policy": {"hash_required": True},
                        "apps": {"git": {"signature_required": True, "rollout_percent": 100}}
                    }
                }
            }
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump(data, file_obj)
            store = InstallPolicyStore(policy_file_path=file_path, environment_name="prod", rollout_key="u1")
            policy = store.get_policy("git")
            self.assertTrue(policy.get("hash_required"))
            self.assertTrue(policy.get("signature_required"))

    def test_policy_store_rollout_blocks_when_percent_zero(self):
        """灰度比例为0时不应应用应用级策略。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            data = {
                "version": "1.0",
                "default_policy": {"hash_required": False},
                "environments": {
                    "prod": {
                        "apps": {"git": {"hash_required": True, "rollout_percent": 0}}
                    }
                }
            }
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump(data, file_obj)
            store = InstallPolicyStore(policy_file_path=file_path, environment_name="prod", rollout_key="u1")
            policy = store.get_policy("git")
            self.assertFalse(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_prefers_remote_policy(self, mock_urlopen):
        """配置远程策略源时应优先读取远程配置。"""
        remote_data = {"git": {"hash_required": True, "signature_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(policy_file_path=file_path, policy_url="https://policy.example.com/latest.json")
            policy = store.get_policy("git")
            self.assertTrue(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_fallback_local_when_remote_hash_mismatch(self, mock_urlopen):
        """远程策略哈希不匹配时应回退到本地策略。"""
        remote_data = {"git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json",
                expected_sha256="deadbeef"
            )
            policy = store.get_policy("git")
            self.assertFalse(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_remote_signature_check(self, mock_urlopen):
        """远程策略签名校验通过时应加载远程策略。"""
        remote_data = {"git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        signature = hmac.new(b"secret", raw_bytes, hashlib.sha256).hexdigest()
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json",
                expected_signature=signature,
                signature_key="secret"
            )
            policy = store.get_policy("git")
            self.assertTrue(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_remote_version_rollback_protected(self, mock_urlopen):
        """远程版本低于本地版本时应触发回退保护。"""
        remote_data = {"version": "1.0", "git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"version": "2.0", "git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json"
            )
            policy = store.get_policy("git")
            self.assertFalse(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_remote_requires_approval(self, mock_urlopen):
        """启用审批门禁且远程策略未审批时应回退本地策略。"""
        remote_data = {"version": "2.0", "git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"version": "1.0", "git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json",
                require_remote_approval=True
            )
            policy = store.get_policy("git")
            self.assertFalse(policy.get("hash_required"))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_writes_audit_log(self, mock_urlopen):
        """远程策略加载过程应写入审计日志。"""
        remote_data = {"version": "2.0", "metadata": {"approved": True, "approved_by": "ops", "approval_id": "APR-20260323-001"}, "git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            audit_file_path = os.path.join(temp_dir, "audit.jsonl")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"version": "1.0", "git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json",
                require_remote_approval=True,
                audit_file_path=audit_file_path
            )
            store.get_policy("git")
            self.assertTrue(os.path.exists(audit_file_path))
            with open(audit_file_path, "r", encoding="utf-8") as file_obj:
                lines = [line.strip() for line in file_obj if line.strip()]
            self.assertTrue(any("remote_accepted" in line for line in lines))
            self.assertTrue(any("APR-20260323-001" in line for line in lines))

    @patch("tools.policy_store.urllib.request.urlopen")
    def test_policy_store_read_audit_events_by_approval_id(self, mock_urlopen):
        """应支持按审批追踪ID检索审计事件。"""
        remote_data = {"version": "2.0", "metadata": {"approved": True, "approved_by": "ops", "approval_id": "APR-TRACE-001"}, "git": {"hash_required": True}}
        raw_bytes = json.dumps(remote_data).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = raw_bytes
        mock_urlopen.return_value.__enter__.return_value = mock_response

        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = os.path.join(temp_dir, "policy.json")
            audit_file_path = os.path.join(temp_dir, "audit.jsonl")
            with open(file_path, "w", encoding="utf-8") as file_obj:
                json.dump({"version": "1.0", "git": {"hash_required": False}}, file_obj)
            store = InstallPolicyStore(
                policy_file_path=file_path,
                policy_url="https://policy.example.com/latest.json",
                require_remote_approval=True,
                audit_file_path=audit_file_path
            )
            store.get_policy("git")
            events = store.read_audit_events(event="remote_accepted", approval_id="APR-TRACE-001")
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].get("approval_id"), "APR-TRACE-001")


if __name__ == "__main__":
    unittest.main()

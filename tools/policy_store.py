import json
import hashlib
import hmac
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional


class InstallPolicyStore:
    """安装策略配置中心，负责读取并提供应用安装策略。"""

    def __init__(
        self,
        policy_file_path: str = None,
        environment_name: str = None,
        rollout_key: str = None,
        policy_url: str = None,
        expected_sha256: str = None,
        expected_signature: str = None,
        signature_key: str = None,
        allow_version_rollback: bool = False,
        require_remote_approval: bool = False,
        audit_file_path: str = None,
        remote_timeout_sec: int = 5
    ):
        """初始化策略中心并指定策略文件路径。"""
        default_path = Path(__file__).resolve().parents[1] / "config" / "install_policies.json"
        self.policy_file_path = Path(policy_file_path) if policy_file_path else default_path
        self.backup_file_path = Path(str(self.policy_file_path) + ".last_good")
        self.audit_file_path = Path(audit_file_path) if audit_file_path else Path(__file__).resolve().parents[1] / "logs" / "policy_audit.jsonl"
        self.environment_name = environment_name or os.getenv("INSTALLAGENT_ENV", "default")
        self.rollout_key = rollout_key or os.getenv("INSTALLAGENT_ROLLOUT_KEY", "local")
        self.policy_url = policy_url or os.getenv("INSTALLAGENT_POLICY_URL")
        self.expected_sha256 = expected_sha256 or os.getenv("INSTALLAGENT_POLICY_SHA256")
        self.expected_signature = expected_signature or os.getenv("INSTALLAGENT_POLICY_SIGNATURE")
        self.signature_key = signature_key or os.getenv("INSTALLAGENT_POLICY_HMAC_KEY")
        self.allow_version_rollback = allow_version_rollback or os.getenv("INSTALLAGENT_ALLOW_POLICY_ROLLBACK", "false").lower() == "true"
        self.require_remote_approval = require_remote_approval or os.getenv("INSTALLAGENT_REQUIRE_POLICY_APPROVAL", "false").lower() == "true"
        self.remote_timeout_sec = remote_timeout_sec
        self._cache = None
        self._last_approval_id = None

    def get_policy(self, app_name: str) -> Dict:
        """按应用名获取安装策略，未命中时返回空配置。"""
        policies = self._load_policies()
        if not policies:
            return {}
        app_name_lower = app_name.lower()

        if "environments" in policies:
            return self._get_policy_from_versioned_schema(policies, app_name_lower)
        return self._get_policy_from_flat_schema(policies, app_name_lower)

    def _load_policies(self) -> Dict:
        """加载策略文件并做最小结构校验。"""
        if self._cache is not None:
            return self._cache
        remote_policies = self._load_policies_from_remote()
        if remote_policies is not None:
            self._cache = remote_policies
            return self._cache
        local_policies = self._load_policies_from_local()
        if local_policies is not None:
            self._cache = local_policies
            return self._cache
        backup_policies = self._load_policies_from_backup()
        if backup_policies is not None:
            self._cache = backup_policies
            return self._cache
        self._cache = {}
        return self._cache

    def _load_policies_from_remote(self) -> Optional[Dict]:
        """从远程策略源拉取配置，失败返回 None。"""
        if not self.policy_url:
            self._audit_policy_event("remote_skipped", reason="policy_url_not_configured")
            return None
        try:
            with urllib.request.urlopen(self.policy_url, timeout=self.remote_timeout_sec) as response:
                raw_bytes = response.read()
            if not self._verify_remote_integrity(raw_bytes):
                self._audit_policy_event("remote_rejected", reason="integrity_check_failed")
                return None
            data = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(data, dict):
                self._audit_policy_event("remote_rejected", reason="invalid_json_schema")
                return None
            if not self._is_remote_approved(data):
                self._audit_policy_event("remote_rejected", reason="approval_required")
                return None
            self._last_approval_id = self._extract_approval_id(data)
            if self._is_version_rollback(data):
                self._audit_policy_event("remote_rejected", reason="version_rollback_detected")
                return None
            self._save_last_good_policies(data)
            self._audit_policy_event(
                "remote_accepted",
                version=str(data.get("version", "")),
                approval_id=self._last_approval_id
            )
            if isinstance(data, dict):
                return data
            return None
        except Exception:
            self._audit_policy_event("remote_failed", reason="request_or_parse_exception")
            return None

    def _load_policies_from_local(self) -> Optional[Dict]:
        """从本地策略文件加载配置。"""
        if not self.policy_file_path.exists():
            return None
        try:
            with self.policy_file_path.open("r", encoding="utf-8") as file_obj:
                data = json.load(file_obj)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _load_policies_from_backup(self) -> Optional[Dict]:
        """从最后一次有效策略备份加载配置。"""
        if not self.backup_file_path.exists():
            return None
        try:
            with self.backup_file_path.open("r", encoding="utf-8") as file_obj:
                data = json.load(file_obj)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _save_last_good_policies(self, policies: Dict) -> None:
        """保存最后一次有效策略到本地备份文件。"""
        try:
            self.backup_file_path.parent.mkdir(parents=True, exist_ok=True)
            with self.backup_file_path.open("w", encoding="utf-8") as file_obj:
                json.dump(policies, file_obj, ensure_ascii=False, indent=2)
            self._audit_policy_event("backup_saved", path=str(self.backup_file_path))
        except Exception:
            return

    def _is_remote_approved(self, remote_data: Dict) -> bool:
        """判断远程策略是否满足审批门禁要求。"""
        if not self.require_remote_approval:
            return True
        metadata = remote_data.get("metadata", {})
        if not isinstance(metadata, dict):
            return False
        approved = metadata.get("approved")
        approved_by = metadata.get("approved_by")
        approval_id = metadata.get("approval_id")
        return (
            approved is True
            and isinstance(approved_by, str)
            and approved_by.strip() != ""
            and isinstance(approval_id, str)
            and approval_id.strip() != ""
        )

    def _extract_approval_id(self, remote_data: Dict) -> Optional[str]:
        """提取远程策略审批追踪ID。"""
        metadata = remote_data.get("metadata", {})
        if not isinstance(metadata, dict):
            return None
        approval_id = metadata.get("approval_id")
        if isinstance(approval_id, str) and approval_id.strip() != "":
            return approval_id
        return None

    def _verify_remote_integrity(self, raw_bytes: bytes) -> bool:
        """验证远程策略完整性与签名。"""
        if self.expected_sha256:
            remote_hash = hashlib.sha256(raw_bytes).hexdigest().lower()
            if remote_hash != self.expected_sha256.lower():
                return False
        if self.expected_signature:
            if not self.signature_key:
                return False
            mac = hmac.new(self.signature_key.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest().lower()
            if not hmac.compare_digest(mac, self.expected_signature.lower()):
                return False
        return True

    def _is_version_rollback(self, remote_data: Dict) -> bool:
        """判断远程策略是否触发版本回退保护。"""
        if self.allow_version_rollback:
            return False
        remote_version = self._parse_version(remote_data.get("version"))
        if not remote_version:
            return False
        baseline_data = self._load_policies_from_local() or self._load_policies_from_backup() or {}
        baseline_version = self._parse_version(baseline_data.get("version"))
        if not baseline_version:
            return False
        return remote_version < baseline_version

    def _parse_version(self, version_text: str) -> tuple:
        """解析版本字符串为可比较元组。"""
        if not version_text or not isinstance(version_text, str):
            return tuple()
        parts = []
        for segment in version_text.split("."):
            if segment.isdigit():
                parts.append(int(segment))
            else:
                return tuple()
        return tuple(parts)

    def _get_policy_from_flat_schema(self, policies: Dict, app_name: str) -> Dict:
        """兼容旧版平铺结构策略。"""
        policy = policies.get(app_name, {})
        return policy.copy() if isinstance(policy, dict) else {}

    def _get_policy_from_versioned_schema(self, policies: Dict, app_name: str) -> Dict:
        """读取新版分环境策略并按灰度规则决策。"""
        merged_policy = {}
        default_policy = policies.get("default_policy", {})
        if isinstance(default_policy, dict):
            merged_policy.update(default_policy)

        environments = policies.get("environments", {})
        env_config = environments.get(self.environment_name, {})
        if not isinstance(env_config, dict):
            return merged_policy

        env_default_policy = env_config.get("default_policy", {})
        if isinstance(env_default_policy, dict):
            merged_policy.update(env_default_policy)

        app_policies = env_config.get("apps", {})
        if not isinstance(app_policies, dict):
            return merged_policy

        app_policy = app_policies.get(app_name)
        if not isinstance(app_policy, dict):
            return merged_policy

        rollout_percent = app_policy.get("rollout_percent")
        if isinstance(rollout_percent, int) and not self._is_in_rollout(app_name, rollout_percent):
            return merged_policy

        normalized_policy = {k: v for k, v in app_policy.items() if k != "rollout_percent"}
        merged_policy.update(normalized_policy)
        return merged_policy

    def _is_in_rollout(self, app_name: str, rollout_percent: int) -> bool:
        """按任务键与应用名做一致性灰度判定。"""
        if rollout_percent <= 0:
            return False
        if rollout_percent >= 100:
            return True
        hash_input = f"{self.rollout_key}:{self.environment_name}:{app_name}"
        bucket = int(hashlib.sha256(hash_input.encode("utf-8")).hexdigest(), 16) % 100
        return bucket < rollout_percent

    def _audit_policy_event(self, event: str, **kwargs) -> None:
        """记录策略加载审计事件。"""
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "environment": self.environment_name,
            "policy_url": self.policy_url
        }
        payload.update(kwargs)
        try:
            self.audit_file_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_file_path.open("a", encoding="utf-8") as file_obj:
                file_obj.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            return

    def read_audit_events(self, event: str = None, approval_id: str = None, limit: int = 200) -> List[Dict]:
        """读取策略审计事件，支持按事件类型和审批ID过滤。"""
        if not self.audit_file_path.exists():
            return []
        results: List[Dict] = []
        try:
            with self.audit_file_path.open("r", encoding="utf-8") as file_obj:
                for line in file_obj:
                    content = line.strip()
                    if not content:
                        continue
                    try:
                        payload = json.loads(content)
                    except json.JSONDecodeError:
                        continue
                    if event and payload.get("event") != event:
                        continue
                    if approval_id and payload.get("approval_id") != approval_id:
                        continue
                    results.append(payload)
                    if len(results) >= limit:
                        break
        except Exception:
            return []
        return results

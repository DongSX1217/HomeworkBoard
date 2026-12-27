"""Student directory and password management.

Password storage format (``data/password.json``)::

    {"90250404": "scrypt:32768:8:1$<salt>$<hash>"}

Legacy plaintext entries are automatically hashed on startup (and on successful
login as a fallback for multi-worker deployments).  Accounts without an entry
use the configured initial password (legacy default ``0000``, compatibility
mode).
"""
from __future__ import annotations

import hmac
import logging
import math
from dataclasses import dataclass
from typing import Any

from ..security import (
    FailureThrottle,
    hash_password,
    is_password_hash,
    validate_new_password,
    verify_password,
)
from ..storage import DataPaths, JsonFile
from .audit import AuditLogger

logger = logging.getLogger(__name__)

_GENERIC_ERROR = "姓名、学号或密码不正确，请重试。"


@dataclass
class AuthResult:
    success: bool
    user: dict[str, str] | None = None
    error: str = ""
    retry_after: int = 0


class AuthService:
    def __init__(self, paths: DataPaths, audit: AuditLogger, config: Any):
        self.paths = paths
        self.audit = audit
        self.config = config
        self._students = JsonFile(paths.data("students.json"), dict)
        self._passwords = JsonFile(paths.data("password.json"), dict)
        self._account_throttle = FailureThrottle(
            config.get("LOGIN_MAX_ATTEMPTS", 5),
            config.get("LOGIN_WINDOW_SECONDS", 900),
            config.get("LOGIN_LOCKOUT_SECONDS", 600),
        )
        self._ip_throttle = FailureThrottle(
            config.get("LOGIN_IP_MAX_ATTEMPTS", 30),
            config.get("LOGIN_IP_WINDOW_SECONDS", 900),
            config.get("LOGIN_IP_LOCKOUT_SECONDS", 900),
        )
        self.initialize()

    # ------------------------------------------------------------- startup
    def initialize(self) -> None:
        """Create/migrate data files without ever keeping plaintext passwords."""
        raw_students = self._students.read()
        if isinstance(raw_students, list):
            converted = {
                str(item.get("name", "")).strip(): str(item.get("student_id", "")).strip()
                for item in raw_students
                if isinstance(item, dict) and str(item.get("name", "")).strip()
            }
            self._students.write(converted)
        elif not isinstance(raw_students, dict):
            self._students.write({})
        elif not self._students.path.exists():
            self._students.write({})

        raw_passwords = self._passwords.read()
        if not isinstance(raw_passwords, dict):
            raw_passwords = {}
        if self.config.get("AUTO_MIGRATE_PASSWORDS", True):
            changed = 0
            migrated: dict[str, str] = {}
            for student_id, value in raw_passwords.items():
                key = str(student_id).strip()
                if not key:
                    continue
                if isinstance(value, str) and value.strip():
                    if is_password_hash(value.strip()):
                        migrated[key] = value.strip()
                    else:
                        migrated[key] = hash_password(value.strip())
                        changed += 1
            if changed or not self._passwords.path.exists():
                self._passwords.write(migrated)
                if changed:
                    logger.info("Migrated %d legacy plaintext password entries to password hashes", changed)

    # ------------------------------------------------------------- students
    def students(self) -> dict[str, str]:
        raw = self._students.read()
        if not isinstance(raw, dict):
            return {}
        return {str(k).strip(): str(v).strip() for k, v in raw.items() if str(k).strip()}

    def find_student(self, name: str, student_id: str) -> tuple[str, str] | None:
        name = (name or "").strip()
        student_id = (student_id or "").strip()
        if not name or not student_id:
            return None
        for stored_name, stored_id in self.students().items():
            if str(stored_name).strip() == name and str(stored_id).strip() == student_id:
                return str(stored_name).strip(), str(stored_id).strip()
        return None

    # ------------------------------------------------------------- passwords
    def _passwords_data(self) -> dict[str, str]:
        raw = self._passwords.read()
        if not isinstance(raw, dict):
            return {}
        return {str(k).strip(): str(v) for k, v in raw.items() if str(k).strip()}

    def _stored_password(self, student_id: str) -> str | None:
        value = self._passwords_data().get(student_id)
        return value if value else None

    def _default_password(self) -> str:
        return str(self.config.get("DEFAULT_STUDENT_PASSWORD", "0000"))

    def _password_matches(self, stored: str | None, candidate: str) -> bool:
        if stored:
            return verify_password(stored, candidate)
        return hmac.compare_digest(self._default_password(), candidate)

    def _save_hash(self, student_id: str, password: str) -> None:
        hashed = hash_password(password)

        def _update(data: Any) -> dict[str, str]:
            current = data if isinstance(data, dict) else {}
            current = {str(k).strip(): str(v) for k, v in current.items() if str(k).strip()}
            current[student_id] = hashed
            return current

        self._passwords.update(_update)

    # ------------------------------------------------------------- login
    def authenticate(self, name: str, student_id: str, password: str, ip: str) -> AuthResult:
        name = (name or "").strip()
        student_id = (student_id or "").strip()
        # Compatibility: the old site stripped whitespace from submitted passwords.
        password = (password or "").strip()

        if not name or not student_id or not password:
            return AuthResult(False, error="请输入姓名、学号和密码。")

        account_key = f"acct:{ip}:{student_id.lower()}"
        ip_key = f"ip:{ip}"
        wait = max(self._account_throttle.retry_after(account_key), self._ip_throttle.retry_after(ip_key))
        if wait:
            minutes = max(1, math.ceil(wait / 60))
            return AuthResult(False, error=f"尝试次数过多，请约 {minutes} 分钟后再试。", retry_after=wait)

        matched = self.find_student(name, student_id)
        stored = self._stored_password(matched[1]) if matched else None
        authenticated = bool(matched) and self._password_matches(stored, password)

        if authenticated and matched:
            # Upgrade legacy plaintext rows on first successful login.
            if stored and not is_password_hash(stored):
                try:
                    self._save_hash(matched[1], password)
                except OSError:
                    logger.exception("Could not upgrade legacy password hash")
            self._account_throttle.reset(account_key)
            self._ip_throttle.reset(ip_key)
            self.audit.login(matched[0], matched[1], ip, success=True)
            return AuthResult(True, user={"name": matched[0], "student_id": matched[1]})

        # Failed login: record against both account+IP and IP, log without secrets.
        wait_account = self._account_throttle.record_failure(account_key)
        wait_ip = self._ip_throttle.record_failure(ip_key)
        self.audit.login(name, student_id, ip, success=False)
        wait = max(wait_account, wait_ip)
        if wait:
            minutes = max(1, math.ceil(wait / 60))
            return AuthResult(False, error=f"尝试次数过多，请约 {minutes} 分钟后再试。", retry_after=wait)
        return AuthResult(False, error=_GENERIC_ERROR)

    # ------------------------------------------------------------- password change
    def change_password(
        self, student_id: str, current_password: str, new_password: str, confirm_password: str, ip: str
    ) -> tuple[bool, str]:
        current_password = (current_password or "").strip()
        new_password = (new_password or "").strip()
        confirm_password = (confirm_password or "").strip()
        stored = self._stored_password(student_id)
        if not self._password_matches(stored, current_password):
            return False, "当前密码不正确！"
        valid, message = validate_new_password(new_password)
        if not valid:
            return False, message
        if new_password != confirm_password:
            return False, "新密码和确认密码不匹配！"
        self._save_hash(student_id, new_password)
        self.audit.operation(
            "修改登录密码",
            {"student_id": student_id, "password_changed": True},
            ip,
        )
        return True, "密码设置成功！下次登录请使用新密码。"

    def reset_password(self, student_id: str, ip: str) -> tuple[bool, str]:
        def _update(data: Any) -> dict[str, str]:
            current = data if isinstance(data, dict) else {}
            current = {str(k).strip(): str(v) for k, v in current.items() if str(k).strip()}
            current.pop(student_id, None)
            return current

        existed = student_id in self._passwords_data()
        self._passwords.update(_update)
        self.audit.operation(
            "重置登录密码",
            {"student_id": student_id, "reset_to_default": True},
            ip,
        )
        if existed:
            return True, "密码已重置为默认密码！"
        return True, "您当前使用的是默认密码，无需重置！"

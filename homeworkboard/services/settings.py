"""Runtime site settings edited from the admin page.

Overrides are persisted in ``data/settings.json`` and applied on startup
(environment variables still take precedence).  Saving from the admin page
updates ``app.config`` immediately so changes such as the maintenance switch
take effect without a restart.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..storage import JsonFile

# key -> expected python type in ``app.config``
EDITABLE_SETTINGS: dict[str, type] = {
    "SITE_NAME": str,
    "SITE_TAGLINE": str,
    "HOMEWORK_MAINTENANCE": bool,
    "HOMEWORK_REQUIRE_LOGIN": bool,
    "HOMEWORK_MAINTENANCE_UNTIL": str,
    "DEFAULT_STUDENT_PASSWORD": str,
    "SHOW_DEFAULT_PASSWORD_HINT": bool,
    "MAX_UPLOAD_BYTES": int,
    "MONTHLY_UPLOAD_QUOTA_BYTES": int,
    "AI_MODEL": str,
    "AI_OCR_MODEL": str,
}

_BOOL_SETTINGS = {
    "HOMEWORK_MAINTENANCE",
    "HOMEWORK_REQUIRE_LOGIN",
    "SHOW_DEFAULT_PASSWORD_HINT",
}

_MAX_UPLOAD_MB_LIMIT = 10240  # 10 GB
_MAX_QUOTA_MB_LIMIT = 102400  # 100 GB


def _coerce(key: str, value: Any) -> Any | None:
    expected = EDITABLE_SETTINGS.get(key)
    if expected is None:
        return None
    if expected is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if expected is int:
        if isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if expected is str:
        return value if isinstance(value, str) else None
    return None


class SettingsService:
    def __init__(self, paths, config: Any):
        self.config = config
        self._file = JsonFile(paths.data("settings.json"), dict)

    # ------------------------------------------------------------ startup
    @staticmethod
    def load_overrides(settings_path: Path, skip_keys: set[str] | None = None) -> dict[str, Any]:
        """Read persisted overrides, ignoring unknown or malformed entries."""
        skip = skip_keys or set()
        if not settings_path.exists():
            return {}
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        overrides: dict[str, Any] = {}
        for key, value in raw.items():
            if key in skip:
                continue
            coerced = _coerce(key, value)
            if coerced is not None:
                overrides[key] = coerced
        return overrides

    # ------------------------------------------------------------ reading
    def overrides(self) -> dict[str, Any]:
        raw = self._file.read()
        if not isinstance(raw, dict):
            return {}
        return {
            key: coerced
            for key, value in raw.items()
            if (coerced := _coerce(key, value)) is not None
        }

    def form_values(self) -> dict[str, Any]:
        config = self.config
        return {
            "SITE_NAME": str(config.get("SITE_NAME", "")),
            "SITE_TAGLINE": str(config.get("SITE_TAGLINE", "")),
            "HOMEWORK_MAINTENANCE": bool(config.get("HOMEWORK_MAINTENANCE", True)),
            "HOMEWORK_REQUIRE_LOGIN": bool(config.get("HOMEWORK_REQUIRE_LOGIN", False)),
            "HOMEWORK_MAINTENANCE_UNTIL": str(config.get("HOMEWORK_MAINTENANCE_UNTIL", "")),
            "DEFAULT_STUDENT_PASSWORD": str(config.get("DEFAULT_STUDENT_PASSWORD", "0000")),
            "SHOW_DEFAULT_PASSWORD_HINT": bool(config.get("SHOW_DEFAULT_PASSWORD_HINT", True)),
            "MAX_UPLOAD_MB": max(1, int(config.get("MAX_UPLOAD_BYTES", 1536 * 1024 * 1024)) // (1024 * 1024)),
            "MONTHLY_QUOTA_MB": max(
                1, int(config.get("MONTHLY_UPLOAD_QUOTA_BYTES", 2 * 1024 * 1024 * 1024)) // (1024 * 1024)
            ),
            "AI_MODEL": str(config.get("AI_MODEL", "")),
            "AI_OCR_MODEL": str(config.get("AI_OCR_MODEL", "")),
        }

    def env_locked_keys(self) -> list[str]:
        return [key for key in EDITABLE_SETTINGS if key in os.environ]

    # ------------------------------------------------------------ updating
    def update_from_form(self, form: Any) -> tuple[bool, str]:
        errors: list[str] = []
        updates: dict[str, Any] = {}

        site_name = str(form.get("SITE_NAME") or "").strip()
        if not site_name:
            errors.append("站点名称不能为空")
        elif len(site_name) > 80:
            errors.append("站点名称不能超过 80 个字符")
        else:
            updates["SITE_NAME"] = site_name

        tagline = str(form.get("SITE_TAGLINE") or "").strip()
        if len(tagline) > 200:
            errors.append("站点标语不能超过 200 个字符")
        else:
            updates["SITE_TAGLINE"] = tagline

        updates["HOMEWORK_MAINTENANCE"] = str(form.get("HOMEWORK_MAINTENANCE") or "").lower() in {
            "1", "on", "true", "yes"
        }
        updates["HOMEWORK_REQUIRE_LOGIN"] = str(form.get("HOMEWORK_REQUIRE_LOGIN") or "").lower() in {
            "1", "on", "true", "yes"
        }
        updates["SHOW_DEFAULT_PASSWORD_HINT"] = str(
            form.get("SHOW_DEFAULT_PASSWORD_HINT") or ""
        ).lower() in {"1", "on", "true", "yes"}

        until = str(form.get("HOMEWORK_MAINTENANCE_UNTIL") or "").strip()
        if len(until) > 100:
            errors.append("预计恢复时间不能超过 100 个字符")
        else:
            updates["HOMEWORK_MAINTENANCE_UNTIL"] = until

        password = str(form.get("DEFAULT_STUDENT_PASSWORD") or "").strip()
        min_len = int(self.config.get("PASSWORD_MIN_LENGTH", 4))
        max_len = int(self.config.get("PASSWORD_MAX_LENGTH", 16))
        if len(password) < min_len or len(password) > max_len:
            errors.append(f"默认初始密码长度必须在 {min_len}-{max_len} 位之间")
        elif any(ord(ch) < 32 for ch in password):
            errors.append("默认初始密码不能包含控制字符")
        else:
            updates["DEFAULT_STUDENT_PASSWORD"] = password

        max_upload_mb = self._parse_mb(
            form.get("MAX_UPLOAD_MB"), "单文件上传上限", _MAX_UPLOAD_MB_LIMIT, errors
        )
        if max_upload_mb is not None:
            updates["MAX_UPLOAD_BYTES"] = max_upload_mb * 1024 * 1024
        quota_mb = self._parse_mb(
            form.get("MONTHLY_QUOTA_MB"), "每月上传配额", _MAX_QUOTA_MB_LIMIT, errors
        )
        if quota_mb is not None:
            updates["MONTHLY_UPLOAD_QUOTA_BYTES"] = quota_mb * 1024 * 1024

        for key, label in (("AI_MODEL", "AI 主模型"), ("AI_OCR_MODEL", "OCR 模型")):
            value = str(form.get(key) or "").strip()
            if not value:
                errors.append(f"{label}不能为空")
            elif len(value) > 100:
                errors.append(f"{label}不能超过 100 个字符")
            else:
                updates[key] = value

        if errors:
            return False, "；".join(errors) + "。"

        def _mutate(data: Any) -> dict[str, Any]:
            current = dict(data) if isinstance(data, dict) else {}
            current.update(updates)
            return current

        self._file.update(_mutate)
        self.apply(updates)
        return True, "设置已保存并立即生效。"

    @staticmethod
    def _parse_mb(raw: Any, label: str, limit: int, errors: list[str]) -> int | None:
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            errors.append(f"{label}必须是整数（MB）")
            return None
        if value < 1 or value > limit:
            errors.append(f"{label}必须在 1-{limit} MB 之间")
            return None
        return value

    def apply(self, updates: dict[str, Any]) -> None:
        for key, value in updates.items():
            if key in EDITABLE_SETTINGS:
                self.config[key] = value
        max_bytes = int(self.config.get("MAX_UPLOAD_BYTES", 1536 * 1024 * 1024))
        self.config["MAX_CONTENT_LENGTH"] = max_bytes + 32 * 1024 * 1024

"""IP-based access rules backed by ``data/ips.json`` and configuration."""
from __future__ import annotations

import ipaddress
from typing import Any

from flask import current_app, request

from ..security import get_client_ip, get_current_user, ip_in_entries
from ..storage import DataPaths, JsonFile

_IP_LIST_KEYS = {
    "banned_ips": "banned_ips",
    "notice_blocked": "禁止编辑公告",
    "admin_ips": "admin_ips",
}


class AccessService:
    def __init__(self, paths: DataPaths, admins: Any = None):
        self.paths = paths
        self.admins = admins
        self._file = JsonFile(paths.data("ips.json"), dict)

    def _data(self) -> dict:
        raw = self._file.read()
        if not isinstance(raw, dict):
            raw = {}
        return raw

    def _entries(self, key: str) -> list:
        value = self._data().get(key, [])
        return value if isinstance(value, list) else []

    def list_entries(self, key: str) -> list[str]:
        alias = _IP_LIST_KEYS.get(key, key)
        return [str(item).strip() for item in self._entries(alias) if str(item).strip()]

    def is_banned(self, ip: str | None = None) -> bool:
        ip = ip or get_client_ip()
        return ip_in_entries(ip, self._entries("banned_ips"))

    def can_edit_notice(self, ip: str | None = None) -> bool:
        ip = ip or get_client_ip()
        return not ip_in_entries(ip, self._entries("禁止编辑公告"))

    def is_admin_account(self) -> bool:
        """True when the logged-in student account is a configured admin."""
        if self.admins is None:
            return False
        user = get_current_user()
        if not user:
            return False
        return bool(self.admins.is_admin_account(user.get("student_id")))

    def is_admin_ip(self, ip: str | None = None) -> bool:
        """Legacy IP-based admin rights (data/ips.json, ADMIN_IPS, localhost)."""
        ip = ip or get_client_ip()
        entries = list(self._entries("admin_ips"))
        extra = current_app.config.get("ADMIN_IPS", "")
        if isinstance(extra, str):
            entries.extend(part.strip() for part in extra.split(",") if part.strip())
        elif isinstance(extra, (list, tuple)):
            entries.extend(extra)
        if ip_in_entries(ip, entries):
            return True
        trusted = current_app.config.get("TRUSTED_PROXIES", "")
        has_proxy = bool(trusted.strip()) if isinstance(trusted, str) else bool(trusted)
        if has_proxy:
            return False
        if request.remote_addr in {"127.0.0.1", "::1"}:
            # If a local reverse proxy is forwarding requests (but TRUSTED_PROXIES
            # was not configured), treat every request as potentially remote; do
            # not hand out implicit admin rights in that ambiguous setup.
            forwarded = request.headers.get("X-Forwarded-For") or request.headers.get(
                "X-Real-IP"
            ) or request.headers.get("Forwarded")
            return not bool(forwarded)
        return False

    def is_admin(self, ip: str | None = None) -> bool:
        """Admin rights: admin account, explicit admin_ips/config, or local access.

        When a reverse proxy is configured (TRUSTED_PROXIES non-empty), direct
        localhost requests are not automatically treated as admin because the
        real client IP is recovered from X-Forwarded-For instead.  Add the
        admin's real IP to data/ips.json ``admin_ips`` in that deployment.
        """
        if self.is_admin_account():
            return True
        return self.is_admin_ip(ip)

    # ------------------------------------------------------- IP rule management
    def add_ip_entry(self, key: str, value: str) -> tuple[bool, str]:
        alias = _IP_LIST_KEYS.get(key)
        if alias is None:
            return False, "未知的规则类型。"
        entry = str(value or "").strip()
        if not entry:
            return False, "请输入 IP 地址或 CIDR 网段。"
        try:
            if "/" in entry:
                ipaddress.ip_network(entry, strict=False)
            else:
                ipaddress.ip_address(entry)
        except ValueError:
            return False, "IP 地址或 CIDR 格式不正确。"
        if entry in self.list_entries(alias):
            return False, f"{entry} 已存在。"

        def _mutate(data: Any) -> dict[str, Any]:
            current = data if isinstance(data, dict) else {}
            items = current.get(alias)
            if not isinstance(items, list):
                items = []
            items.append(entry)
            current[alias] = items
            return current

        self._file.update(_mutate)
        return True, f"已添加 {entry}。"

    def remove_ip_entry(self, key: str, value: str) -> tuple[bool, str]:
        alias = _IP_LIST_KEYS.get(key)
        if alias is None:
            return False, "未知的规则类型。"
        entry = str(value or "").strip()
        if not entry:
            return False, "参数不正确。"
        removed = {"count": 0}

        def _mutate(data: Any) -> dict[str, Any]:
            current = data if isinstance(data, dict) else {}
            items = current.get(alias)
            if not isinstance(items, list):
                items = []
            kept = []
            for item in items:
                if str(item).strip() == entry:
                    removed["count"] += 1
                    continue
                kept.append(item)
            current[alias] = kept
            return current

        self._file.update(_mutate)
        if removed["count"] == 0:
            return False, f"未找到 {entry}。"
        return True, f"已移除 {entry}。"

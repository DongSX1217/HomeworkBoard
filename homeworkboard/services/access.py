"""IP-based access rules backed by ``data/ips.json`` and configuration."""
from __future__ import annotations

from flask import current_app, request

from ..security import get_client_ip, ip_in_entries
from ..storage import DataPaths, JsonFile


class AccessService:
    def __init__(self, paths: DataPaths):
        self.paths = paths
        self._file = JsonFile(paths.data("ips.json"), dict)

    def _data(self) -> dict:
        raw = self._file.read()
        if not isinstance(raw, dict):
            raw = {}
        return raw

    def _entries(self, key: str) -> list:
        value = self._data().get(key, [])
        return value if isinstance(value, list) else []

    def is_banned(self, ip: str | None = None) -> bool:
        ip = ip or get_client_ip()
        return ip_in_entries(ip, self._entries("banned_ips"))

    def can_edit_notice(self, ip: str | None = None) -> bool:
        ip = ip or get_client_ip()
        return not ip_in_entries(ip, self._entries("禁止编辑公告"))

    def is_admin(self, ip: str | None = None) -> bool:
        """Admin rights: explicit admin_ips/config, or direct local access.

        When a reverse proxy is configured (TRUSTED_PROXIES non-empty), direct
        localhost requests are not automatically treated as admin because the
        real client IP is recovered from X-Forwarded-For instead.  Add the
        admin's real IP to data/ips.json ``admin_ips`` in that deployment.
        """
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

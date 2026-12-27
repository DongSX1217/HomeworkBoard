"""Anonymous/real-name text submissions for the class fun area."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..sanitize import sanitize_html
from ..storage import DataPaths, JsonFile
from .audit import AuditLogger

MAX_CONTENT_LENGTH = 1600
MAX_PER_24H = 15
MIN_INTERVAL_SECONDS = 30


class FunContentService:
    def __init__(self, paths: DataPaths, audit: AuditLogger):
        self.paths = paths
        self.audit = audit
        # Historical location; the file contains a JSON array (not JSON-lines).
        self._file = JsonFile(paths.log("input.log"), list)

    def _load(self) -> list[dict[str, Any]]:
        raw = self._file.read()
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    def check_limits(self, name: str, student_id: str) -> dict[str, bool]:
        now = datetime.now()
        past_24_hours = now - timedelta(hours=24)
        past_30_seconds = now - timedelta(seconds=MIN_INTERVAL_SECONDS)
        within_24h = 0
        within_30s = 0
        for entry in self._load():
            if entry.get("name") == name and str(entry.get("student_id")) == str(student_id):
                try:
                    entry_time = datetime.strptime(str(entry.get("timestamp", "")), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if entry_time >= past_24_hours:
                    within_24h += 1
                if entry_time >= past_30_seconds:
                    within_30s += 1
        return {"within_30s": within_30s >= 1, "within_24h": within_24h >= MAX_PER_24H}

    def submit(self, name: str, student_id: str, content: str, anonymous: bool, ip: str) -> tuple[bool, str]:
        content = content if isinstance(content, str) else ""
        if not content.strip():
            return False, "内容不能为空！"
        if len(content) > MAX_CONTENT_LENGTH:
            return False, f"内容不能超过{MAX_CONTENT_LENGTH}字符！"
        limits = self.check_limits(name, student_id)
        if limits["within_30s"]:
            return False, "提交过于频繁，请间隔至少30秒再提交！"
        if limits["within_24h"]:
            return False, f"您今天的提交次数已达上限（{MAX_PER_24H}次）！"

        entry = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "content": content,
            "name": name,
            "student_id": student_id,
            "ip_address": ip,
            "anonymous": bool(anonymous),
        }

        def _mutate(data: Any) -> list[dict[str, Any]]:
            items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            items.append(entry)
            return items

        self._file.update(_mutate)
        return True, "提交成功！"

    def list_for_view(self, student_id: str, is_admin: bool = False) -> list[dict[str, Any]]:
        items = self._load()
        result: list[dict[str, Any]] = []
        for entry in items:
            timestamp = str(entry.get("timestamp", ""))
            content = str(entry.get("content", ""))
            anonymous = bool(entry.get("anonymous"))
            owner_id = str(entry.get("student_id", ""))
            display_name = "匿名" if anonymous else str(entry.get("name", ""))
            result.append(
                {
                    "name": display_name,
                    "student_id": "匿名" if anonymous else owner_id,
                    "timestamp": timestamp,
                    "content": content,
                    "content_html": sanitize_html(content),
                    "anonymous": anonymous,
                    "can_delete": bool(is_admin or (owner_id and owner_id == str(student_id))),
                }
            )
        result.sort(key=lambda item: item["timestamp"], reverse=True)
        return result

    def delete(
        self, timestamp: str, content: str, student_id: str, ip: str, is_admin: bool = False
    ) -> tuple[bool, str]:
        timestamp = str(timestamp or "")
        content = str(content or "")
        if not timestamp or not content:
            return False, "无效的请求"
        outcome = {"matched": 0, "deleted": 0, "denied": 0}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            remaining: list[dict[str, Any]] = []
            for entry in items:
                if str(entry.get("timestamp", "")) == timestamp and str(entry.get("content", "")) == content:
                    outcome["matched"] += 1
                    owner_id = str(entry.get("student_id", ""))
                    if is_admin or (owner_id and owner_id == str(student_id)):
                        outcome["deleted"] += 1
                        continue
                    outcome["denied"] += 1
                remaining.append(entry)
            return remaining

        self._file.update(_mutate)
        if outcome["deleted"] == 0:
            if outcome["matched"] == 0:
                return False, "未找到该内容，可能已被删除。"
            return False, "删除失败，可能是权限不足"
        self.audit.operation(
            "删除提交内容",
            {
                "timestamp": timestamp,
                "deleted_count": outcome["deleted"],
                "content_preview": content[:80],
            },
            ip,
        )
        return True, "删除成功"

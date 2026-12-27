"""Class notice board: viewing, adding and editing public notices."""
from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from typing import Any

from ..sanitize import sanitize_html
from ..storage import DataPaths, JsonFile
from .audit import AuditLogger

MAX_TITLE = 120
MAX_AUTHOR = 60
MAX_CATEGORY = 40
MAX_CONTENT = 5000


class NoticeError(ValueError):
    pass


class NoticeService:
    def __init__(self, paths: DataPaths, audit: AuditLogger):
        self.paths = paths
        self.audit = audit
        self._file = JsonFile(paths.data("notices.json"), list)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    @staticmethod
    def _clean(payload: Any) -> dict[str, str]:
        if not isinstance(payload, dict):
            raise NoticeError("请求数据格式不正确。")
        title = str(payload.get("title") or "").strip()
        author = str(payload.get("author") or "").strip()
        raw_content = str(payload.get("content") or "").strip()
        category = str(payload.get("cat") or payload.get("category") or "").strip() or "未分类"
        if not title:
            raise NoticeError("公告标题不能为空。")
        if not author:
            raise NoticeError("发布人不能为空。")
        if not raw_content:
            raise NoticeError("公告内容不能为空。")
        if len(title) > MAX_TITLE:
            raise NoticeError(f"公告标题不能超过 {MAX_TITLE} 个字符。")
        if len(author) > MAX_AUTHOR:
            raise NoticeError(f"发布人不能超过 {MAX_AUTHOR} 个字符。")
        if len(category) > MAX_CATEGORY:
            raise NoticeError(f"分类不能超过 {MAX_CATEGORY} 个字符。")
        if len(raw_content) > MAX_CONTENT:
            raise NoticeError(f"公告内容不能超过 {MAX_CONTENT} 个字符。")
        safe_content = sanitize_html(raw_content)
        if not safe_content:
            raise NoticeError("公告内容不能为空。")
        return {"title": title, "cat": category, "author": author, "content": safe_content}

    @staticmethod
    def _normalize(item: Any) -> dict[str, str] | None:
        if not isinstance(item, dict):
            return None
        try:
            cleaned = NoticeService._clean(item)
        except NoticeError:
            return None
        return {
            "id": str(item.get("id") or ""),
            "title": cleaned["title"],
            "cat": cleaned["cat"],
            "author": cleaned["author"],
            "content": cleaned["content"],
            "date": str(item.get("date") or ""),
        }

    # ------------------------------------------------------------ public API
    def list_notices(self) -> list[dict[str, str]]:
        raw = self._file.read()
        if not isinstance(raw, list):
            return []
        result: list[dict[str, str]] = []
        for item in raw:
            normalized = self._normalize(item)
            if normalized is not None:
                result.append(normalized)
        return result

    def add(self, payload: Any, ip: str) -> dict[str, str]:
        cleaned = self._clean(payload)
        new_notice: dict[str, str] = {}
        error: list[str] = []

        def _mutate(data: Any) -> list[dict[str, str]]:
            notices = data if isinstance(data, list) else []
            # Keep only dict entries, cap pathological growth of public edits.
            notices = [item for item in notices if isinstance(item, dict)][-1000:]
            new_notice.update(
                {
                    "id": f"notice_{int(time.time() * 1000)}_{secrets.token_urlsafe(4)}",
                    "title": cleaned["title"],
                    "cat": cleaned["cat"],
                    "author": cleaned["author"],
                    "content": cleaned["content"],
                    "date": self._now_iso(),
                }
            )
            notices.append(dict(new_notice))
            return notices

        try:
            self._file.update(_mutate)
        except OSError as exc:
            error.append(str(exc))
        if error:
            raise NoticeError("公告保存失败，请稍后重试。")
        self.audit.operation("添加公告", dict(new_notice), ip)
        return new_notice

    def edit(self, payload: Any, ip: str) -> dict[str, str]:
        if not isinstance(payload, dict):
            raise NoticeError("请求数据格式不正确。")
        notice_id = str(payload.get("id") or "").strip()
        if not notice_id:
            raise NoticeError("缺少公告 ID。")
        cleaned = self._clean(payload)
        old_notice: dict[str, Any] = {}
        not_found = {"value": False}
        updated: dict[str, str] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            notices = data if isinstance(data, list) else []
            result: list[dict[str, Any]] = []
            found = False
            for item in notices:
                if not isinstance(item, dict):
                    continue
                if not found and str(item.get("id")) == notice_id:
                    found = True
                    old_notice.update(item)
                    new_item = dict(item)
                    new_item.update(cleaned)
                    new_item["date"] = self._now_iso()
                    updated.update(
                        {
                            "id": str(new_item.get("id")),
                            "title": str(new_item.get("title")),
                            "cat": str(new_item.get("cat")),
                            "author": str(new_item.get("author")),
                            "content": str(new_item.get("content")),
                            "date": str(new_item.get("date")),
                        }
                    )
                    result.append(new_item)
                else:
                    result.append(item)
            if not found:
                not_found["value"] = True
                return notices
            return result

        try:
            self._file.update(_mutate)
        except OSError:
            raise NoticeError("公告保存失败，请稍后重试。")
        if not_found["value"]:
            raise NoticeError("未找到要编辑的公告。")
        self.audit.operation("编辑公告", {"old": old_notice, "new": updated}, ip)
        return updated

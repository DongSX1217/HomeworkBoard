"""Admin account directory.

Admin accounts are student IDs that carry administrative rights.  They come
from two sources:

* local configuration / environment (``ADMIN_ACCOUNTS``, default 90250404 and
  90250400) — these cannot be removed from the admin page;
* accounts added from the admin page, persisted in ``data/admins.json``.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ..config import parse_list
from ..storage import DataPaths, JsonFile

_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_-]{2,32}$")


class AdminService:
    def __init__(self, paths: DataPaths, config: Any):
        self.paths = paths
        self.config = config
        self._file = JsonFile(paths.data("admins.json"), dict)

    # ------------------------------------------------------------ loading
    def config_accounts(self) -> list[str]:
        raw = self.config.get("ADMIN_ACCOUNTS", ())
        return list(parse_list(raw))

    def _data(self) -> dict[str, Any]:
        raw = self._file.read()
        if isinstance(raw, list):
            raw = {"admins": raw}
        if not isinstance(raw, dict):
            return {"admins": []}
        return raw

    def file_entries(self) -> list[dict[str, str]]:
        raw = self._data().get("admins", [])
        if not isinstance(raw, list):
            return []
        entries: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw:
            if isinstance(item, str):
                item = {"student_id": item}
            if not isinstance(item, dict):
                continue
            student_id = str(item.get("student_id", "")).strip()
            if not student_id or student_id in seen:
                continue
            seen.add(student_id)
            entries.append(
                {
                    "student_id": student_id,
                    "name": str(item.get("name", "")).strip(),
                    "added_by": str(item.get("added_by", "")).strip(),
                    "added_at": str(item.get("added_at", "")).strip(),
                }
            )
        return entries

    def file_accounts(self) -> list[str]:
        return [entry["student_id"] for entry in self.file_entries()]

    def all_accounts(self) -> set[str]:
        return set(self.config_accounts()) | set(self.file_accounts())

    def is_admin_account(self, student_id: str | None) -> bool:
        if not student_id:
            return False
        return str(student_id).strip() in self.all_accounts()

    # ------------------------------------------------------------ listing
    def list_admins(self, students: dict[str, str] | None = None) -> list[dict[str, str]]:
        """Return every admin with name and source (``config`` or ``page``)."""
        names_by_id: dict[str, str] = {}
        for name, student_id in (students or {}).items():
            sid = str(student_id).strip()
            if sid and sid not in names_by_id:
                names_by_id[sid] = str(name).strip()
        entries_by_id = {entry["student_id"]: entry for entry in self.file_entries()}
        result: list[dict[str, str]] = []
        for sid in self.config_accounts():
            result.append(
                {
                    "student_id": sid,
                    "name": names_by_id.get(sid, "未在学生名单中"),
                    "source": "config",
                    "added_by": "本地配置",
                    "added_at": "",
                }
            )
        for sid in self.file_accounts():
            entry = entries_by_id.get(sid, {})
            result.append(
                {
                    "student_id": sid,
                    "name": names_by_id.get(sid) or entry.get("name") or "未在学生名单中",
                    "source": "page",
                    "added_by": entry.get("added_by", ""),
                    "added_at": entry.get("added_at", ""),
                }
            )
        return result

    # ------------------------------------------------------------ mutations
    def add_admin(
        self, student_id: str, added_by: str, students: dict[str, str] | None = None
    ) -> tuple[bool, str]:
        student_id = str(student_id or "").strip()
        if not _ACCOUNT_RE.match(student_id):
            return False, "学号格式不正确。"
        if student_id in self.all_accounts():
            return False, f"学号 {student_id} 已经是管理员账号。"
        names_by_id = {
            str(sid).strip(): str(name).strip()
            for name, sid in (students or {}).items()
            if str(sid).strip()
        }
        if students is not None and student_id not in names_by_id:
            return False, f"学号 {student_id} 不在学生名单中，无法设为管理员。"
        entry = {
            "student_id": student_id,
            "name": names_by_id.get(student_id, ""),
            "added_by": str(added_by or "").strip(),
            "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        def _mutate(data: Any) -> dict[str, Any]:
            if isinstance(data, list):
                data = {"admins": data}
            current = data if isinstance(data, dict) else {}
            admins = current.get("admins")
            if not isinstance(admins, list):
                admins = []
            admins.append(entry)
            current["admins"] = admins
            return current

        self._file.update(_mutate)
        return True, f"已将 {student_id}（{entry['name'] or '未知'}）设为管理员账号。"

    def remove_admin(self, student_id: str, removed_by: str = "") -> tuple[bool, str]:
        student_id = str(student_id or "").strip()
        if not student_id:
            return False, "学号不能为空。"
        if student_id in self.config_accounts():
            return False, "该账号由本地配置指定，无法在管理页面移除。"
        if student_id not in self.file_accounts():
            return False, f"未找到通过管理页面添加的管理员 {student_id}。"

        def _mutate(data: Any) -> dict[str, Any]:
            if isinstance(data, list):
                data = {"admins": data}
            current = data if isinstance(data, dict) else {}
            admins = current.get("admins")
            if not isinstance(admins, list):
                admins = []
            kept = []
            for item in admins:
                sid = item.get("student_id") if isinstance(item, dict) else item
                if str(sid).strip() == student_id:
                    continue
                kept.append(item)
            current["admins"] = kept
            return current

        self._file.update(_mutate)
        return True, f"已移除管理员账号 {student_id}。"

"""Homework board business logic (currently paused by HOMEWORK_MAINTENANCE).

Data files and old templates are intentionally preserved so that clearing the
configuration flag restores the original functionality.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, Iterable

from ..security import verify_configured_secret
from ..storage import DataPaths, JsonFile
from .audit import AuditLogger

MAX_CONTENT_LENGTH = 5000
MAX_LABEL_NAME = 40
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_LABELS: list[dict[str, Any]] = [
    {"id": 1, "name": "课前由科代表或小组长检查", "color": "#3498db"},
    {"id": 2, "name": "课前由授课教师检查", "color": "#3498db"},
    {"id": 3, "name": "小组任务", "color": "#3498db"},
    {"id": 4, "name": "自行核对答案", "color": "#9a8e0e"},
    {"id": 5, "name": "复习作业", "color": "#3498db"},
    {"id": 6, "name": "预习作业", "color": "#3498db"},
    {"id": 7, "name": "拓展任务", "color": "#9f6019"},
    {"id": 8, "name": "选做", "color": "#2eba1c"},
    {"id": 9, "name": "教师布置", "color": "#3498db"},
    {"id": 0, "name": "未知标签", "color": "#808080"},
]

DEFAULT_SUBJECTS: list[dict[str, Any]] = [
    {"id": 1, "name": "语文", "order": 1, "common_words": []},
    {"id": 2, "name": "数学", "order": 2, "common_words": []},
    {"id": 3, "name": "英语", "order": 3, "common_words": []},
    {"id": 4, "name": "物理", "order": 4, "common_words": []},
    {"id": 5, "name": "化学", "order": 5, "common_words": []},
    {"id": 6, "name": "生物学", "order": 6, "common_words": []},
    {"id": 7, "name": "历史", "order": 7, "common_words": []},
    {"id": 8, "name": "地理", "order": 8, "common_words": []},
    {"id": 9, "name": "思想政治", "order": 9, "common_words": []},
    {"id": 10, "name": "其他", "order": 10, "common_words": []},
]

UNKNOWN_LABEL = "未知标签"


class HomeworkError(ValueError):
    pass


class HomeworkService:
    def __init__(self, paths: DataPaths, audit: AuditLogger, config: Any):
        self.paths = paths
        self.audit = audit
        self.config = config
        self._submissions = JsonFile(paths.data("submissions.json"), list)
        self._labels = JsonFile(paths.data("labels.json"), list)
        self._subjects = JsonFile(paths.data("subjects.json"), list)
        self._global_words = JsonFile(paths.data("global_words.json"), list)

    # ------------------------------------------------------------ loaders
    def submissions(self) -> list[dict[str, Any]]:
        raw = self._submissions.read()
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict)]

    def grouped_submissions(self) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for submission in self.submissions():
            subject = str(submission.get("subject", "")).strip() or "未分类"
            grouped.setdefault(subject, []).append(submission)
        return grouped

    def labels(self) -> list[dict[str, Any]]:
        raw = self._labels.read()
        if not isinstance(raw, list) or not self._labels.path.exists():
            self._labels.write(copy.deepcopy(DEFAULT_LABELS))
            return copy.deepcopy(DEFAULT_LABELS)
        result: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                label_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            color = str(item.get("color", "")).strip()
            if not _COLOR_RE.match(color):
                color = "#808080" if name == UNKNOWN_LABEL else "#3498db"
            result.append({"id": label_id, "name": name, "color": color})
        return result

    def subjects(self) -> list[dict[str, Any]]:
        raw = self._subjects.read()
        if not isinstance(raw, list) or not self._subjects.path.exists():
            self._subjects.write(copy.deepcopy(DEFAULT_SUBJECTS))
            raw = copy.deepcopy(DEFAULT_SUBJECTS)
        result: list[dict[str, Any]] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            try:
                subject_id = int(item.get("id"))
            except (TypeError, ValueError):
                subject_id = index + 1
            try:
                order = int(item.get("order", index + 1))
            except (TypeError, ValueError):
                order = index + 1
            words_raw = item.get("common_words", [])
            words = [str(word).strip() for word in words_raw if str(word).strip()] if isinstance(words_raw, list) else []
            result.append({"id": subject_id, "name": name, "order": order, "common_words": words})
        result.sort(key=lambda subject: subject.get("order", 999))
        return result

    def global_words(self) -> list[str]:
        if self._global_words.path.exists():
            raw = self._global_words.read()
            if isinstance(raw, list):
                return [str(word).strip() for word in raw if str(word).strip()]
        # Legacy fallback: common words shared by more than one subject.
        counts: dict[str, int] = {}
        for subject in self.subjects():
            for word in subject.get("common_words", []):
                counts[word] = counts.get(word, 0) + 1
        return [word for word, count in counts.items() if count > 1]

    def board_context(self) -> dict[str, Any]:
        return {
            "submissions": self.grouped_submissions(),
            "labels": self.labels(),
            "subjects": self.subjects(),
        }

    def api_board_payload(self) -> dict[str, Any]:
        return {"submissions": self.grouped_submissions(), "labels": self.labels()}

    # ------------------------------------------------------------ validation
    def _validate_fields(self, subject: str, content: str, deadline: str) -> tuple[str, str, str]:
        subject = str(subject or "").strip()
        content = str(content or "")
        deadline = str(deadline or "").strip()
        if not subject:
            raise HomeworkError("请选择学科")
        subject_names = {item["name"] for item in self.subjects()}
        if subject_names and subject not in subject_names:
            raise HomeworkError("请选择有效的学科")
        if len(content.strip()) < 2:
            raise HomeworkError("内容至少需要2个字符")
        if len(content) > MAX_CONTENT_LENGTH:
            raise HomeworkError(f"内容不能超过 {MAX_CONTENT_LENGTH} 个字符")
        if deadline:
            try:
                datetime.strptime(deadline, "%Y-%m-%d")
            except ValueError as exc:
                raise HomeworkError("截止日期格式不正确") from exc
        return subject, content, deadline

    def _resolve_labels(self, label_ids: Iterable[Any], labels: list[dict[str, Any]]) -> tuple[list[str], list[int]]:
        wanted: list[int] = []
        for raw in label_ids or []:
            try:
                wanted.append(int(raw))
            except (TypeError, ValueError):
                continue
        selected_labels: list[str] = []
        selected_ids: list[int] = []
        for label in labels:
            if label["id"] in wanted and label["id"] not in selected_ids:
                selected_labels.append(label["name"])
                selected_ids.append(label["id"])
        if not selected_labels:
            unknown = next((label for label in labels if label["name"] == UNKNOWN_LABEL), None)
            if unknown:
                selected_labels.append(unknown["name"])
                selected_ids.append(unknown["id"])
        return selected_labels, selected_ids

    # ------------------------------------------------------------ CRUD
    def get_homework(self, homework_id: int) -> dict[str, Any] | None:
        for submission in self.submissions():
            try:
                if int(submission.get("id")) == int(homework_id):
                    return submission
            except (TypeError, ValueError):
                continue
        return None

    def publish(
        self, subject: str, content: str, label_ids: Iterable[Any], deadline: str, ip: str
    ) -> dict[str, Any]:
        subject, content, deadline = self._validate_fields(subject, content, deadline)
        labels = self.labels()
        selected_labels, selected_ids = self._resolve_labels(label_ids, labels)
        created: dict[str, Any] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            submissions = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            next_id = max([int(item.get("id", 0) or 0) for item in submissions], default=0) + 1
            submission = {
                "id": next_id,
                "subject": subject,
                "content": content,
                "labels": selected_labels,
                "label_ids": selected_ids,
                "deadline": deadline,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            created.update(submission)
            submissions.append(submission)
            return submissions

        self._submissions.update(_mutate)
        self.audit.operation(
            "添加作业",
            {
                "id": created["id"],
                "subject": subject,
                "content": content,
                "labels": selected_labels,
                "deadline": deadline or "无截止日期",
            },
            ip,
        )
        return created

    def update(
        self, homework_id: int, subject: str, content: str, label_ids: Iterable[Any], deadline: str, ip: str
    ) -> dict[str, Any]:
        subject, content, deadline = self._validate_fields(subject, content, deadline)
        labels = self.labels()
        selected_labels, selected_ids = self._resolve_labels(label_ids, labels)
        updated: dict[str, Any] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            submissions = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            for item in submissions:
                try:
                    matches = int(item.get("id")) == int(homework_id)
                except (TypeError, ValueError):
                    matches = False
                if matches:
                    item["subject"] = subject
                    item["content"] = content
                    item["labels"] = selected_labels
                    item["label_ids"] = selected_ids
                    item["deadline"] = deadline
                    item["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    updated.update(item)
                    break
            return submissions

        self._submissions.update(_mutate)
        if not updated:
            raise HomeworkError("作业未找到！可能已被其他用户删除。")
        self.audit.operation(
            "编辑作业",
            {
                "id": homework_id,
                "subject": subject,
                "content": content,
                "labels": selected_labels,
                "deadline": deadline or "无截止日期",
            },
            ip,
        )
        return updated

    def delete(self, homework_id: int, ip: str) -> dict[str, Any]:
        removed: dict[str, Any] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            submissions = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            remaining: list[dict[str, Any]] = []
            for item in submissions:
                try:
                    matches = int(item.get("id")) == int(homework_id)
                except (TypeError, ValueError):
                    matches = False
                if matches and not removed:
                    removed.update(item)
                    continue
                remaining.append(item)
            return remaining

        self._submissions.update(_mutate)
        if not removed:
            raise HomeworkError("作业未找到！")
        self.audit.operation(
            "删除作业",
            {
                "id": homework_id,
                "subject": removed.get("subject"),
                "content": removed.get("content"),
                "labels": removed.get("labels"),
                "deadline": removed.get("deadline"),
            },
            ip,
        )
        return removed

    def clear_all(self, password: str, ip: str) -> tuple[bool, str, int]:
        configured = self.config.get("HOMEWORK_CLEAR_PASSWORD_HASH") or ""
        if not verify_configured_secret(password or "", configured):
            return False, "密码错误！", 401
        old_submissions = self.submissions()
        self._submissions.write([])
        self.audit.operation("清空所有作业", old_submissions, ip)
        return True, "所有作业已清空！", 200

    # ------------------------------------------------------------ labels
    def _save_labels(self, labels: list[dict[str, Any]]) -> None:
        self._labels.write(labels)

    @staticmethod
    def _normalize_color(value: str | None, fallback: str = "#3498db") -> str:
        color = str(value or "").strip()
        return color if _COLOR_RE.match(color) else fallback

    def add_label(self, name: str, color: str | None, ip: str) -> tuple[bool, str]:
        name = str(name or "").strip()
        if not name:
            return False, "标签名称不能为空！"
        if len(name) > MAX_LABEL_NAME:
            return False, f"标签名称不能超过 {MAX_LABEL_NAME} 个字符！"
        labels = self.labels()
        if any(label["name"] == name for label in labels):
            return False, "标签已存在！"
        new_id = max([label["id"] for label in labels], default=0) + 1
        labels.append({"id": new_id, "name": name, "color": self._normalize_color(color)})
        self._save_labels(labels)
        self.audit.operation("添加标签", {"id": new_id, "name": name}, ip)
        return True, "标签添加成功！"

    def update_label(self, label_id: int, name: str, color: str | None, ip: str) -> tuple[bool, str]:
        name = str(name or "").strip()
        labels = self.labels()
        target = next((label for label in labels if label["id"] == int(label_id)), None)
        if target is None:
            return False, "无效的标签ID或名称！"
        if target["name"] == UNKNOWN_LABEL:
            return False, '无法修改"未知标签"！'
        if not name:
            return False, "无效的标签ID或名称！"
        if len(name) > MAX_LABEL_NAME:
            return False, f"标签名称不能超过 {MAX_LABEL_NAME} 个字符！"
        if any(label["name"] == name and label["id"] != target["id"] for label in labels):
            return False, "标签名称已存在！"
        target["name"] = name
        target["color"] = self._normalize_color(color, target.get("color", "#3498db"))
        self._save_labels(labels)
        self.audit.operation("编辑标签", {"id": label_id, "name": name, "color": target["color"]}, ip)
        return True, "标签更新成功！"

    def delete_label(self, label_id: int, ip: str) -> tuple[bool, str]:
        labels = self.labels()
        target = next((label for label in labels if label["id"] == int(label_id)), None)
        if target is None:
            return False, "无效的标签ID！"
        if target["name"] == UNKNOWN_LABEL:
            return False, '无法删除"未知标签"！'
        labels = [label for label in labels if label["id"] != int(label_id)]
        self._save_labels(labels)
        self.audit.operation("删除标签", {"id": label_id, "name": target["name"]}, ip)
        return True, "标签删除成功！"

    # ------------------------------------------------------------ subjects
    def update_subject_order(self, names: Iterable[Any], orders: Iterable[Any], ip: str) -> tuple[bool, str]:
        names_list = [str(name) for name in names]
        orders_list = list(orders)
        subjects = self.subjects()
        for name, raw_order in zip(names_list, orders_list):
            try:
                order = int(raw_order)
            except (TypeError, ValueError):
                continue
            for subject in subjects:
                if subject["name"] == name:
                    subject["order"] = order
                    break
        subjects.sort(key=lambda subject: subject["order"])
        self._subjects.write(subjects)
        self.audit.operation("更新科目顺序", {subject["name"]: subject["order"] for subject in subjects}, ip)
        return True, "科目顺序更新成功！"

    def add_common_word(self, subject_id: int | None, word: str, is_global: bool, ip: str) -> tuple[bool, str]:
        word = str(word or "").strip()
        if not word:
            return False, "常用词不能为空！"
        if len(word) > 100:
            return False, "常用词不能超过 100 个字符！"
        if is_global:
            words = self.global_words()
            if word not in words:
                words.append(word)
                self._global_words.write(words)
            self.audit.operation("添加通用常用词", {"word": word}, ip)
            return True, f'通用常用词"{word}"添加成功！'
        if subject_id is None:
            return False, "请选择科目！"
        subjects = self.subjects()
        found = False
        for subject in subjects:
            if subject["id"] == int(subject_id):
                found = True
                if word not in subject["common_words"]:
                    subject["common_words"].append(word)
                break
        if not found:
            return False, "科目不存在！"
        self._subjects.write(subjects)
        self.audit.operation("添加常用词", {"subject_id": subject_id, "word": word}, ip)
        return True, f'常用词"{word}"添加成功！'

    def remove_common_word(self, subject_id: int | None, word: str, is_global: bool, ip: str) -> tuple[bool, str]:
        word = str(word or "").strip()
        if not word:
            return False, "常用词不能为空！"
        if is_global:
            words = self.global_words()
            if word in words:
                words.remove(word)
                self._global_words.write(words)
            self.audit.operation("删除通用常用词", {"word": word}, ip)
            return True, f'通用常用词"{word}"删除成功！'
        if subject_id is None:
            return False, "请选择科目！"
        subjects = self.subjects()
        found = False
        for subject in subjects:
            if subject["id"] == int(subject_id):
                found = True
                if word in subject["common_words"]:
                    subject["common_words"].remove(word)
                break
        if not found:
            return False, "科目不存在！"
        self._subjects.write(subjects)
        self.audit.operation("删除常用词", {"subject_id": subject_id, "word": word}, ip)
        return True, f'常用词"{word}"删除成功！'

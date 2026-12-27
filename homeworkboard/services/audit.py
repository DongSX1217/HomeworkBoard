"""Audit logging service.

Log files keep their historical names/fields under ``data/logs/`` so existing
logs remain readable.  Passwords/tokens must never be passed to these helpers.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..storage import DataPaths, append_json_line, read_json_lines


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class AuditLogger:
    def __init__(self, paths: DataPaths):
        self.paths = paths

    def operation(self, operation: str, details, ip_address: str) -> None:
        append_json_line(
            self.paths.log("operation.log"),
            {
                "timestamp": _now(),
                "operation": operation,
                "details": details,
                "ip_address": ip_address,
            },
        )

    def login(self, name: str, student_id: str, ip_address: str, success: bool = True) -> None:
        append_json_line(
            self.paths.log("login.log"),
            {
                "timestamp": _now(),
                "name": name,
                "student_id": student_id,
                "ip_address": ip_address,
                "success": bool(success),
            },
        )

    def prompt(self, operation: str, details, user_identifier: str, ip_address: str) -> None:
        append_json_line(
            self.paths.log("prompt.log"),
            {
                "timestamp": _now(),
                "operation": operation,
                "details": details,
                "user_identifier": user_identifier,
                "ip_address": ip_address,
            },
        )

    def upload(self, filename: str, upload_path: str, file_size: int, user_name: str, user_id: str, ip_address: str) -> None:
        append_json_line(
            self.paths.log("upload.log"),
            {
                "timestamp": _now(),
                "filename": filename,
                "upload_path": upload_path,
                "file_size": file_size,
                "user_name": user_name,
                "user_id": user_id,
                "ip_address": ip_address,
            },
        )

    def upload_logs(self) -> list[dict]:
        return read_json_lines(self.paths.log("upload.log"))

    def input_logs(self) -> list[dict]:
        return read_json_lines(self.paths.log("input.log"))

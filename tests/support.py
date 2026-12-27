"""Shared test fixtures: isolated data/static directories and a tiny Flask app."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from homeworkboard import create_app
from homeworkboard.config import TestingConfig
from homeworkboard.security import hash_password

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_PASSWORD = "0000"
LEGACY_PASSWORD = "legacy123"
HASHED_PASSWORD = "hashed-pass"
SEE_PASSWORD = "see-pass"
EDIT_PASSWORD = "edit-pass"
CLEAR_PASSWORD = "clear-pass"

META_RE = re.compile(r'name="csrf-token" content="([^"]+)"')


def csrf_from_response(response) -> str | None:
    match = META_RE.search(response.get_data(as_text=True))
    if match:
        return match.group(1)
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))
    return match.group(1) if match else None


def fetch_csrf(client, path: str = "/") -> str:
    response = client.get(path)
    token = csrf_from_response(response)
    if not token:
        raise AssertionError(f"CSRF token not found on {path} (status {response.status_code})")
    return token


def login(client, name: str, student_id: str, password: str, **extra):
    response = client.get("/902504/auth")
    token = csrf_from_response(response)
    assert token, "login page must render a CSRF token"
    data = {"name": name, "student_id": student_id, "password": password, "csrf_token": token, "next": ""}
    return client.post("/902504/auth", data=data, **extra)


def logout(client):
    token = fetch_csrf(client, "/902504")
    return client.post("/902504/logout", data={"csrf_token": token})


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_temp_static(static_dir: Path) -> None:
    """Create a small static tree that mimics the production layout."""
    (static_dir / "css").mkdir(parents=True)
    (static_dir / "js").mkdir(parents=True)
    (static_dir / "file" / "empty").mkdir(parents=True)
    (static_dir / "uploads").mkdir(parents=True)
    (static_dir / "课表").mkdir(parents=True)
    (static_dir / "fontawesome-free-6.4.0-web").mkdir(parents=True)

    (static_dir / "css" / "basic.css").write_text("body{color:#333}\n", encoding="utf-8")
    (static_dir / "css" / "app.css").write_text(".card{}\n", encoding="utf-8")
    (static_dir / "css" / "hidden.css").write_text("hidden-css\n", encoding="utf-8")
    (static_dir / "js" / "app.js").write_text("// app\n", encoding="utf-8")
    (static_dir / "js" / "homework.js").write_text("// homework\n", encoding="utf-8")
    (static_dir / "js" / "protected.js").write_text("protected-js\n", encoding="utf-8")
    (static_dir / "favicon.ico").write_bytes(b"\x00\x01favicon")
    (static_dir / "fontawesome-free-6.4.0-web" / "all.min.css").write_text("/* fa */\n", encoding="utf-8")

    (static_dir / "file" / "secret.txt").write_text("TOP-SECRET-FILE\nsecond line\n", encoding="utf-8")
    (static_dir / "file" / "notes.json").write_text('{"hello": "world"}\n', encoding="utf-8")
    (static_dir / "file" / "sample.html").write_text(
        "<!doctype html><html><body><script>alert('xss')</script><b>static-html</b></body></html>\n",
        encoding="utf-8",
    )
    (static_dir / "file" / "report.docx").write_bytes(b"PK\x03\x04fake-docx-content")
    (static_dir / "file" / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"fake-png")
    (static_dir / "file" / "doc.pdf").write_bytes(b"%PDF-1.4\nfake-pdf")
    (static_dir / "file" / "unsafe.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><circle r="4"/></svg>',
        encoding="utf-8",
    )
    (static_dir / "uploads" / "existing.txt").write_text("existing-upload\n", encoding="utf-8")
    (static_dir / "课表" / "1007.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"timetable")
    (static_dir / "fontawesome-free-6.4.0-web" / "webfonts").mkdir()
    (static_dir / "fontawesome-free-6.4.0-web" / "webfonts" / "fa-solid.woff2").write_bytes(b"font")


class AppEnv:
    """Owns a temporary data/static directory and a configured app + client."""

    def __init__(
        self,
        *,
        homework_maintenance: bool = True,
        homework_require_login: bool = False,
        real_static: bool = False,
        config_overrides: dict | None = None,
        seed: bool = True,
    ):
        self._tmp = tempfile.TemporaryDirectory(prefix="hb-test-")
        self.root = Path(self._tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        (self.data / "logs").mkdir()
        self.static = BASE_DIR / "static" if real_static else self.root / "static"
        if not real_static:
            build_temp_static(self.static)
        if seed:
            self.seed_data()

        attrs = {
            "DATA_DIR": str(self.data),
            "LOG_DIR": str(self.data / "logs"),
            "STATIC_DIR": str(self.static),
            "SECRET_KEY": "unit-test-secret-key-0123456789",
            "TESTING": True,
            "DEBUG": False,
            "HOMEWORK_MAINTENANCE": homework_maintenance,
            "HOMEWORK_REQUIRE_LOGIN": homework_require_login,
            "HOMEWORK_CLEAR_PASSWORD_HASH": hash_password(CLEAR_PASSWORD),
            "AI_SYSTEM_SEE_PASSWORD_HASH": hash_password(SEE_PASSWORD),
            "AI_SYSTEM_EDIT_PASSWORD_HASH": hash_password(EDIT_PASSWORD),
            "DEFAULT_STUDENT_PASSWORD": DEFAULT_PASSWORD,
            "AUTO_MIGRATE_PASSWORDS": True,
            "TRUSTED_PROXIES": "",
            "MAX_UPLOAD_BYTES": 2 * 1024 * 1024,
            "MONTHLY_UPLOAD_QUOTA_BYTES": 8 * 1024 * 1024,
            "SESSION_REFRESH_EACH_REQUEST": False,
            "CSRF_ENABLED": True,
        }
        if config_overrides:
            attrs.update(config_overrides)
        self.config_cls = type("TestConfig", (TestingConfig,), attrs)
        self.app = create_app(self.config_cls)
        self.client = self.app.test_client()

    def seed_data(self) -> None:
        _write_json(self.data / "students.json", {"测试学生": "S001", "另一学生": "S002", "第三学生": "S003"})
        _write_json(
            self.data / "password.json",
            {"S001": LEGACY_PASSWORD, "S003": hash_password(HASHED_PASSWORD)},
        )
        _write_json(
            self.data / "labels.json",
            [
                {"id": 1, "name": "必做", "color": "#3498db"},
                {"id": 2, "name": "选做", "color": "#2eba1c"},
                {"id": 8, "name": "选做二", "color": "#9f6019"},
                {"id": 0, "name": "未知标签", "color": "#808080"},
            ],
        )
        _write_json(
            self.data / "subjects.json",
            [
                {"id": 1, "name": "语文", "order": 1, "common_words": ["背诵"]},
                {"id": 2, "name": "数学", "order": 2, "common_words": ["练习册"]},
                {"id": 3, "name": "英语", "order": 3, "common_words": []},
            ],
        )
        _write_json(self.data / "global_words.json", ["通用词"])
        _write_json(
            self.data / "submissions.json",
            [
                {
                    "id": 1,
                    "subject": "语文",
                    "content": "第一条作业",
                    "labels": ["选做"],
                    "label_ids": [2],
                    "deadline": "2026-12-31",
                    "timestamp": "2026-12-01 10:00:00",
                },
                {
                    "id": 2,
                    "subject": "数学",
                    "content": "第二条作业",
                    "labels": ["未知标签"],
                    "label_ids": [0],
                    "deadline": "",
                    "timestamp": "2026-12-02 11:00:00",
                },
            ],
        )
        _write_json(
            self.data / "notices.json",
            [
                {
                    "id": "n1",
                    "title": "测试公告",
                    "cat": "通知",
                    "author": "老师",
                    "content": "<b>安全</b><script>alert(1)</script>\n第二行",
                    "date": "2026-12-20T00:00:00.000Z",
                }
            ],
        )
        _write_json(self.data / "ips.json", {"banned_ips": [], "禁止编辑公告": [], "admin_ips": []})
        _write_json(
            self.data / "chat_history.json",
            {
                "测试学生_S001": [
                    {"role": "user", "content": "私人历史消息", "timestamp": "2026-12-20 10:00:00"}
                ]
            },
        )
        _write_json(
            self.data / "public_chat_history.json",
            [
                {
                    "user_identifier": "测试学生_S001",
                    "name": "测试学生",
                    "role": "user",
                    "content": "公共历史消息",
                    "timestamp": "2026-12-20 10:01:00",
                },
                {
                    "user_identifier": "另一学生_S002",
                    "name": "另一学生",
                    "role": "user",
                    "content": "另一条公共消息",
                    "timestamp": "2026-12-20 10:02:00",
                },
            ],
        )
        _write_json(
            self.data / "qa_prompt.json",
            [{"id": 1, "question": "QA-SECRET-QUESTION", "answer": "QA-SECRET-ANSWER"}],
        )
        (self.data / "system_prompt.txt").write_text("PRIVATE-PROMPT-CONTENT", encoding="utf-8")
        (self.data / "public_system_prompt.txt").write_text("PUBLIC-SECRET-PROMPT", encoding="utf-8")

    @property
    def services(self):
        return self.app.extensions["hb"]

    def read_json(self, name: str):
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def new_app(self, **overrides):
        """Create another app on the same data dir (e.g. to toggle maintenance)."""
        attrs = dict(self.config_cls.__dict__)
        attrs.update(overrides)
        attrs.pop("__module__", None)
        attrs.pop("__doc__", None)
        attrs.pop("__dict__", None)
        attrs.pop("__weakref__", None)
        cls = type("TestConfigAlt", (TestingConfig,), attrs)
        return create_app(cls)

    def close(self) -> None:
        self._tmp.cleanup()


class AppTestCase(unittest.TestCase):
    """Base test case creating a fresh environment for every test."""

    homework_maintenance = True
    homework_require_login = False
    real_static = False
    config_overrides: dict | None = None

    def setUp(self):
        super().setUp()
        self.env = AppEnv(
            homework_maintenance=self.homework_maintenance,
            homework_require_login=self.homework_require_login,
            real_static=self.real_static,
            config_overrides=self.config_overrides,
        )
        self.app = self.env.app
        self.client = self.env.client

    def tearDown(self):
        self.env.close()
        super().tearDown()

    # ---------------------------------------------------------------- helpers
    def admin_login(self, name="测试学生", student_id="S001", password=LEGACY_PASSWORD):
        return login(self.client, name, student_id, password)

    def token(self, path: str = "/") -> str:
        return fetch_csrf(self.client, path)

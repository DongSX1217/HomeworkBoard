"""Admin accounts, admin dashboard, runtime settings and port parsing."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from homeworkboard.config import Config, parse_list, parse_ports
from tests.support import (
    AppEnv,
    AppTestCase,
    DEFAULT_PASSWORD,
    LEGACY_PASSWORD,
    fetch_csrf,
    login,
)


class PortAndAccountConfigTests(unittest.TestCase):
    def test_parse_ports_supports_both_2026_and_2027(self):
        self.assertEqual(parse_ports("2026,2027"), [2026, 2027])
        self.assertEqual(parse_ports("2027;2026;2026"), [2027, 2026])
        self.assertEqual(parse_ports(""), [])
        self.assertEqual(parse_ports("abc,0,70000"), [])
        self.assertEqual(parse_ports("2026,not-a-port,2027"), [2026, 2027])

    def test_default_admin_accounts_are_90250404_and_90250400(self):
        accounts = parse_list(Config.ADMIN_ACCOUNTS)
        self.assertIn("90250404", accounts)
        self.assertIn("90250400", accounts)

    def test_environment_overrides_local_admin_accounts(self):
        with mock.patch.dict(os.environ, {"ADMIN_ACCOUNTS": "S001, S002"}, clear=False):
            env = AppEnv(config_overrides={"ADMIN_ACCOUNTS": ("LOCAL",)})
        try:
            self.assertEqual(tuple(env.app.config["ADMIN_ACCOUNTS"]), ("S001", "S002"))
        finally:
            env.close()


class AdminPageTests(AppTestCase):
    def _login_admin(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        return fetch_csrf(self.client, "/902504/admin")

    def test_admin_page_requires_login_and_admin(self):
        anonymous = self.env.app.test_client()
        response = anonymous.get("/902504/admin")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/902504/auth", response.headers["Location"])

        other = self.env.app.test_client()
        other.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        login(other, "另一学生", "S002", DEFAULT_PASSWORD)
        self.assertEqual(other.get("/902504/admin").status_code, 403)

        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        response = self.client.get("/902504/admin")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("管理后台", html)
        self.assertIn("站点设置", html)
        self.assertIn("管理员账号", html)

    def test_add_and_remove_admin_accounts(self):
        token = self._login_admin()
        response = self.client.post(
            "/902504/admin",
            data={"action": "add_admin", "student_id": "S002", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("S002", self.env.services.admin.all_accounts())

        # The newly added account becomes an admin even from a remote IP.
        other = self.env.app.test_client()
        other.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        login(other, "另一学生", "S002", DEFAULT_PASSWORD)
        self.assertEqual(other.get("/902504/admin").status_code, 200)

        # Locally configured admin accounts cannot be removed from the page.
        token = fetch_csrf(self.client, "/902504/admin")
        self.client.post(
            "/902504/admin",
            data={"action": "remove_admin", "student_id": "90250404", "csrf_token": token},
        )
        self.assertIn("90250404", self.env.services.admin.all_accounts())

        # Removing the page-added admin revokes admin access immediately.
        token = fetch_csrf(self.client, "/902504/admin")
        response = self.client.post(
            "/902504/admin",
            data={"action": "remove_admin", "student_id": "S002", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("S002", self.env.services.admin.all_accounts())
        self.assertEqual(other.get("/902504/admin").status_code, 403)

    def test_add_admin_rejects_unknown_student_and_duplicates(self):
        token = self._login_admin()
        self.client.post(
            "/902504/admin",
            data={"action": "add_admin", "student_id": "S002", "csrf_token": token},
        )
        token = fetch_csrf(self.client, "/902504/admin")
        self.client.post(
            "/902504/admin",
            data={"action": "add_admin", "student_id": "S002", "csrf_token": token},
        )
        token = fetch_csrf(self.client, "/902504/admin")
        self.client.post(
            "/902504/admin",
            data={"action": "add_admin", "student_id": "S999", "csrf_token": token},
        )
        accounts = self.env.services.admin.all_accounts()
        self.assertIn("S002", accounts)
        self.assertNotIn("S999", accounts)
        entries = self.env.services.admin.file_accounts()
        self.assertEqual(entries.count("S002"), 1)

    def test_update_settings_applies_immediately_and_persists(self):
        token = self._login_admin()
        data = {
            "csrf_token": token,
            "action": "update_settings",
            "SITE_NAME": "新站名",
            "SITE_TAGLINE": "新标语",
            # HOMEWORK_MAINTENANCE omitted -> unchecked -> False
            "HOMEWORK_REQUIRE_LOGIN": "on",
            "HOMEWORK_MAINTENANCE_UNTIL": "明天 08:00",
            "DEFAULT_STUDENT_PASSWORD": "1234",
            "SHOW_DEFAULT_PASSWORD_HINT": "on",
            "MAX_UPLOAD_MB": "100",
            "MONTHLY_QUOTA_MB": "500",
            "AI_MODEL": "model-a",
            "AI_OCR_MODEL": "ocr-b",
        }
        response = self.client.post("/902504/admin", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.app.config["SITE_NAME"], "新站名")
        self.assertFalse(self.app.config["HOMEWORK_MAINTENANCE"])
        self.assertTrue(self.app.config["HOMEWORK_REQUIRE_LOGIN"])
        self.assertEqual(self.app.config["DEFAULT_STUDENT_PASSWORD"], "1234")
        self.assertEqual(self.app.config["MAX_UPLOAD_BYTES"], 100 * 1024 * 1024)
        self.assertEqual(self.app.config["MONTHLY_UPLOAD_QUOTA_BYTES"], 500 * 1024 * 1024)
        self.assertEqual(self.app.config["AI_MODEL"], "model-a")
        self.assertEqual(self.app.config["AI_OCR_MODEL"], "ocr-b")
        self.assertIn("新站名", self.client.get("/").get_data(as_text=True))
        self.assertIn("新标语", self.client.get("/").get_data(as_text=True))
        # Homework board is restored (200 instead of 503) without a restart.
        self.assertEqual(self.client.get("/homework").status_code, 200)

        persisted = self.env.read_json("settings.json")
        self.assertEqual(persisted["SITE_NAME"], "新站名")
        self.assertFalse(persisted["HOMEWORK_MAINTENANCE"])

        restarted = self.env.new_app()
        self.assertEqual(restarted.config["SITE_NAME"], "新站名")
        self.assertFalse(restarted.config["HOMEWORK_MAINTENANCE"])
        self.assertTrue(restarted.config["HOMEWORK_REQUIRE_LOGIN"])

    def test_invalid_settings_are_rejected(self):
        token = self._login_admin()
        data = {
            "csrf_token": token,
            "action": "update_settings",
            "SITE_NAME": "",
            "SITE_TAGLINE": "x",
            "HOMEWORK_MAINTENANCE": "on",
            "HOMEWORK_MAINTENANCE_UNTIL": "",
            "DEFAULT_STUDENT_PASSWORD": "1",
            "MAX_UPLOAD_MB": "0",
            "MONTHLY_QUOTA_MB": "abc",
            "AI_MODEL": "",
            "AI_OCR_MODEL": "ocr",
        }
        response = self.client.post("/902504/admin", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.app.config["SITE_NAME"], "人大附中三亚学校高二年级")
        self.assertTrue(self.app.config["HOMEWORK_MAINTENANCE"])
        self.assertEqual(self.app.config["DEFAULT_STUDENT_PASSWORD"], "0000")
        self.assertFalse((self.env.data / "settings.json").exists())

    def test_manage_ip_rules(self):
        token = self._login_admin()
        response = self.client.post(
            "/902504/admin",
            data={
                "action": "add_ip_rule",
                "list_key": "banned_ips",
                "ip_entry": "198.51.100.7",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("198.51.100.7", self.env.services.access.list_entries("banned_ips"))

        token = fetch_csrf(self.client, "/902504/admin")
        self.client.post(
            "/902504/admin",
            data={
                "action": "add_ip_rule",
                "list_key": "notice_blocked",
                "ip_entry": "not-an-ip",
                "csrf_token": token,
            },
        )
        self.assertEqual(self.env.services.access.list_entries("notice_blocked"), [])

        token = fetch_csrf(self.client, "/902504/admin")
        response = self.client.post(
            "/902504/admin",
            data={
                "action": "remove_ip_rule",
                "list_key": "banned_ips",
                "ip_entry": "198.51.100.7",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.env.services.access.list_entries("banned_ips"), [])

    def test_reset_student_password_and_clear_public_chat(self):
        token = self._login_admin()
        response = self.client.post(
            "/902504/admin",
            data={"action": "reset_student_password", "student_id": "S003", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("S003", self.env.read_json("password.json"))

        fresh = self.env.app.test_client()
        fresh.environ_base["REMOTE_ADDR"] = "203.0.113.8"
        self.assertEqual(login(fresh, "第三学生", "S003", DEFAULT_PASSWORD).status_code, 302)
        self.assertEqual(fresh.get("/902504").status_code, 200)

        token = fetch_csrf(self.client, "/902504/admin")
        response = self.client.post(
            "/902504/admin",
            data={"action": "clear_public_chat", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.env.read_json("public_chat_history.json"), [])


class AdminAccountPermissionTests(unittest.TestCase):
    def _make_env(self, accounts=("S001",)):
        env = AppEnv(config_overrides={"ADMIN_ACCOUNTS": accounts})
        self.addCleanup(env.close)
        return env

    def test_admin_account_bypasses_ai_password_gates(self):
        env = self._make_env()
        client = env.app.test_client()
        client.environ_base["REMOTE_ADDR"] = "203.0.113.4"
        self.assertEqual(login(client, "测试学生", "S001", LEGACY_PASSWORD).status_code, 302)

        page = client.get("/902504/ai-settings").get_data(as_text=True)
        self.assertIn("PUBLIC-SECRET-PROMPT", page)
        self.assertIn("QA-SECRET-QUESTION", page)
        self.assertIn("QA-SECRET-ANSWER", page)

        token = fetch_csrf(client, "/902504/ai-settings")
        response = client.post(
            "/902504/ai-settings",
            data={
                "action": "update_prompt",
                "prompt_type": "public",
                "system_prompt": "ADMIN-NEW-PUBLIC",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            (env.data / "public_system_prompt.txt").read_text(encoding="utf-8"),
            "ADMIN-NEW-PUBLIC",
        )

        token = fetch_csrf(client, "/902504/ai-settings")
        client.post(
            "/902504/ai-settings",
            data={
                "action": "add_qa",
                "qa_question": "管理员问题",
                "qa_answer": "管理员答案",
                "csrf_token": token,
            },
        )
        qa = env.read_json("qa_prompt.json")
        self.assertTrue(any(item["question"] == "管理员问题" for item in qa))

    def test_non_admin_account_does_not_bypass_ai_password_gates(self):
        env = self._make_env(accounts=("S001",))
        client = env.app.test_client()
        client.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        login(client, "另一学生", "S002", DEFAULT_PASSWORD)
        page = client.get("/902504/ai-settings").get_data(as_text=True)
        self.assertNotIn("PUBLIC-SECRET-PROMPT", page)
        self.assertNotIn("QA-SECRET-ANSWER", page)

    def test_admin_account_can_edit_notice_when_ip_is_blocked(self):
        env = self._make_env()
        (env.data / "ips.json").write_text(
            json.dumps({"banned_ips": [], "禁止编辑公告": ["203.0.113.4"], "admin_ips": []}),
            encoding="utf-8",
        )
        client = env.app.test_client()
        client.environ_base["REMOTE_ADDR"] = "203.0.113.4"
        login(client, "测试学生", "S001", LEGACY_PASSWORD)
        token = fetch_csrf(client, "/notice")
        response = client.post(
            "/notice/api?action=add",
            json={"title": "管理员公告", "author": "管理员", "content": "内容"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])

        other = env.app.test_client()
        other.environ_base["REMOTE_ADDR"] = "203.0.113.4"
        login(other, "另一学生", "S002", DEFAULT_PASSWORD)
        token = fetch_csrf(other, "/notice")
        response = other.post(
            "/notice/api?action=add",
            json={"title": "普通用户公告", "author": "用户", "content": "内容"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()

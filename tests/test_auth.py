"""Authentication, password migration, CSRF, throttling and session security."""
from __future__ import annotations

import json
import re

from homeworkboard.security import is_password_hash
from tests.support import (
    AppEnv,
    AppTestCase,
    DEFAULT_PASSWORD,
    HASHED_PASSWORD,
    LEGACY_PASSWORD,
    fetch_csrf,
    login,
    logout,
)


class LoginTests(AppTestCase):
    def test_passwords_are_hashed_on_startup(self):
        raw = self.env.read_json("password.json")
        self.assertTrue(is_password_hash(raw["S001"]))
        self.assertTrue(is_password_hash(raw["S003"]))
        self.assertNotIn(LEGACY_PASSWORD, json.dumps(raw))
        self.assertNotIn(HASHED_PASSWORD, json.dumps(raw))
        # The initial/default password is not written to disk in plaintext.
        self.assertNotIn(DEFAULT_PASSWORD, json.dumps(raw))

    def test_login_with_migrated_legacy_password_and_session_cookie(self):
        response = login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.assertEqual(response.status_code, 302)
        cookie = self.client.get_cookie("hb_session")
        self.assertIsNotNone(cookie)
        # Only an opaque signed session id is stored client-side, never PII.
        self.assertNotIn("测试学生", cookie.value)
        self.assertNotIn("S001", cookie.value)
        self.assertNotIn(LEGACY_PASSWORD, cookie.value)
        self.assertNotIn("user_name", cookie.value)
        set_cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        self.assertIsNone(self.client.get_cookie("fun_name"))
        self.assertIsNone(self.client.get_cookie("fun_student_id"))
        # Server-side session record contains the authenticated identity.
        session_files = list((self.env.data / "sessions").glob("*.json"))
        self.assertEqual(len(session_files), 1)
        session_data = json.loads(session_files[0].read_text(encoding="utf-8"))["data"]
        self.assertEqual(session_data["user_student_id"], "S001")

        page = self.client.get("/902504").get_data(as_text=True)
        self.assertIn("欢迎回来", page)
        self.assertIn("测试学生", page)

        log = (self.env.data / "logs" / "login.log").read_text(encoding="utf-8")
        self.assertIn('"success": true', log)
        self.assertNotIn(LEGACY_PASSWORD, log)

    def test_login_with_default_password(self):
        response = login(self.client, "另一学生", "S002", DEFAULT_PASSWORD)
        self.assertEqual(response.status_code, 302)

    def test_login_with_existing_hash(self):
        response = login(self.client, "第三学生", "S003", HASHED_PASSWORD)
        self.assertEqual(response.status_code, 302)

    def test_wrong_password_and_unknown_user_share_generic_error(self):
        response = login(self.client, "另一学生", "S002", "wrong-pass")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("姓名、学号或密码不正确", html)
        self.assertNotIn("wrong-pass", html)
        self.assertEqual(self.client.get("/902504").status_code, 302)

        response = login(self.client, "不存在的人", "S999", "whatever")
        self.assertEqual(response.status_code, 200)
        self.assertIn("姓名、学号或密码不正确", response.get_data(as_text=True))

    def test_login_rejects_bad_csrf(self):
        response = self.client.post(
            "/902504/auth",
            data={"name": "另一学生", "student_id": "S002", "password": DEFAULT_PASSWORD},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/902504").status_code, 302)

    def test_safe_next_redirect_and_open_redirect_rejection(self):
        response = login(self.client, "另一学生", "S002", DEFAULT_PASSWORD)
        self.assertEqual(response.headers["Location"], "/902504/")
        logout(self.client)

        # A legitimate internal next target is honoured after login.
        token = fetch_csrf(self.client, "/902504/auth")
        data = {
            "name": "另一学生",
            "student_id": "S002",
            "password": DEFAULT_PASSWORD,
            "csrf_token": token,
            "next": "/file?path=file",
        }
        response = self.client.post("/902504/auth", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/file?path=file")
        logout(self.client)

        # External / protocol-relative / backslash targets fall back to the dashboard.
        for target in ("//evil.example/", "https://evil.example/", "/\\evil.example"):
            with self.subTest(target=target):
                token = fetch_csrf(self.client, "/902504/auth")
                data = {
                    "name": "另一学生",
                    "student_id": "S002",
                    "password": DEFAULT_PASSWORD,
                    "csrf_token": token,
                    "next": target,
                }
                response = self.client.post("/902504/auth", data=data)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/902504/")
                logout(self.client)

    def test_login_rate_limit_per_account_and_ip(self):
        for attempt in range(4):
            response = login(self.client, "另一学生", "S002", "bad-password")
            self.assertEqual(response.status_code, 200)
            self.assertIn("姓名、学号或密码不正确", response.get_data(as_text=True))
        response = login(self.client, "另一学生", "S002", "bad-password")
        self.assertEqual(response.status_code, 200)
        self.assertIn("尝试次数过多", response.get_data(as_text=True))

        # Correct password is now blocked for that account from the same IP.
        response = login(self.client, "另一学生", "S002", DEFAULT_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn("尝试次数过多", response.get_data(as_text=True))
        # A different account from the same IP is still allowed.
        response = login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.assertEqual(response.status_code, 302)

    def test_ip_rate_limit_blocks_other_accounts(self):
        env = AppEnv(config_overrides={"LOGIN_IP_MAX_ATTEMPTS": 3, "LOGIN_IP_WINDOW_SECONDS": 900})
        try:
            client = env.app.test_client()
            for _ in range(3):
                login(client, "另一学生", "S002", "bad-password")
            response = login(client, "测试学生", "S001", LEGACY_PASSWORD)
            self.assertEqual(response.status_code, 200)
            self.assertIn("尝试次数过多", response.get_data(as_text=True))
        finally:
            env.close()

    def test_logout_invalidates_old_cookie(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        old_cookie = self.client.get_cookie("hb_session")
        self.assertIsNotNone(old_cookie)
        response = logout(self.client)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/902504/auth")
        self.assertEqual(self.client.get("/902504").status_code, 302)

        other = self.env.app.test_client()
        other.set_cookie("hb_session", old_cookie.value, domain="localhost")
        self.assertEqual(other.get("/902504").status_code, 302)
        self.assertEqual(other.get("/file").status_code, 302)

    def test_logout_requires_post_and_csrf(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.assertEqual(self.client.get("/902504/logout").status_code, 405)
        self.assertEqual(self.client.post("/902504/logout").status_code, 400)
        self.assertEqual(self.client.get("/902504").status_code, 200)


class PrivateAreaTests(AppTestCase):
    PRIVATE_GET_PATHS = [
        "/902504",
        "/902504/",
        "/902504/submit",
        "/902504/view",
        "/902504/upload",
        "/902504/password",
        "/902504/ai-chat",
        "/902504/ai-settings",
        "/902504/ai-chat?type=public",
        "/902504/ai-settings",
        "/902504/solve",
        "/902504/debug/students",
        "/902504/not-a-real-page",
        "/file",
    ]

    def test_anonymous_users_are_redirected_to_login(self):
        for path in self.PRIVATE_GET_PATHS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302, path)
                self.assertIn("/902504/auth?next=", response.headers["Location"])
                self.assertNotIn("测试", response.get_data(as_text=True))

    def test_private_ajax_and_api_requests_get_401_json(self):
        headers = {"X-Requested-With": "XMLHttpRequest"}
        for path in ("/902504/view", "/902504/api/solve", "/api/solve", "/api/files"):
            with self.subTest(path=path):
                method = "post" if path.endswith("solve") else "get"
                response = getattr(self.client, method)(path, headers=headers)
                self.assertEqual(response.status_code, 401, path)
                self.assertTrue(response.is_json)
                self.assertFalse(response.get_json()["success"])

    def test_anonymous_post_is_blocked_before_csrf(self):
        for path in ("/902504/submit", "/902504/delete_input", "/902504/upload", "/902504/logout"):
            with self.subTest(path=path):
                response = self.client.post(path, data={"anything": "value"})
                self.assertEqual(response.status_code, 302)
                self.assertIn("/902504/auth", response.headers["Location"])

    def test_authenticated_pages_replace_old_endpoints_and_debug_backdoor(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        for path in (
            "/902504",
            "/902504/submit",
            "/902504/view",
            "/902504/upload",
            "/902504/password",
            "/902504/ai-chat",
            "/902504/ai-settings",
            "/902504/solve",
            "/file",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/902504/debug/students").status_code, 404)
        self.assertEqual(self.client.get("/902504/not-a-real-page").status_code, 404)

    def test_auth_page_redirects_authenticated_user(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        response = self.client.get("/902504/auth?next=/file")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/file")


class PasswordChangeTests(AppTestCase):
    def test_change_password_rehashes_and_revokes_other_sessions(self):
        second = self.env.app.test_client()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        login(second, "测试学生", "S001", LEGACY_PASSWORD)
        token = fetch_csrf(self.client, "/902504/password")

        # Wrong current password is rejected.
        response = self.client.post(
            "/902504/password",
            data={
                "action": "set_password",
                "current_password": "wrong",
                "new_password": "newpass1",
                "confirm_password": "newpass1",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/902504/password", response.headers["Location"])
        page = self.client.get("/902504/password").get_data(as_text=True)
        self.assertIn("当前密码不正确", page)

        # Too short passwords are rejected (compatibility policy 4-16).
        token = fetch_csrf(self.client, "/902504/password")
        response = self.client.post(
            "/902504/password",
            data={
                "action": "set_password",
                "current_password": LEGACY_PASSWORD,
                "new_password": "123",
                "confirm_password": "123",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("4-16", self.client.get("/902504/password").get_data(as_text=True))

        # Valid change.
        token = fetch_csrf(self.client, "/902504/password")
        response = self.client.post(
            "/902504/password",
            data={
                "action": "set_password",
                "current_password": LEGACY_PASSWORD,
                "new_password": "newpass1",
                "confirm_password": "newpass1",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/902504/")
        raw = (self.env.data / "password.json").read_text(encoding="utf-8")
        self.assertNotIn("newpass1", raw)
        self.assertTrue(is_password_hash(json.loads(raw)["S001"]))

        # Other sessions using the old password are revoked; current stays valid.
        self.assertEqual(second.get("/902504").status_code, 302)
        self.assertEqual(self.client.get("/902504").status_code, 200)

        # Old password no longer works, new password does.
        fresh = self.env.app.test_client()
        response = login(fresh, "测试学生", "S001", LEGACY_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn("姓名、学号或密码不正确", response.get_data(as_text=True))
        response = login(fresh, "测试学生", "S001", "newpass1")
        self.assertEqual(response.status_code, 302)

    def test_reset_password_restores_default(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        token = fetch_csrf(self.client, "/902504/password")
        response = self.client.post(
            "/902504/password",
            data={"action": "reset_password", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("默认密码", self.client.get("/902504/password").get_data(as_text=True))
        self.assertNotIn("S001", self.env.read_json("password.json"))

        fresh = self.env.app.test_client()
        self.assertEqual(login(fresh, "测试学生", "S001", DEFAULT_PASSWORD).status_code, 302)

    def test_password_change_requires_csrf(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        response = self.client.post(
            "/902504/password",
            data={"action": "set_password", "current_password": LEGACY_PASSWORD, "new_password": "newpass1", "confirm_password": "newpass1"},
        )
        self.assertEqual(response.status_code, 400)
        fresh = self.env.app.test_client()
        self.assertEqual(login(fresh, "测试学生", "S001", LEGACY_PASSWORD).status_code, 302)

    def test_session_file_is_not_created_for_unauthenticated_requests(self):
        # CSRF-only anonymous session is expected, but it must not carry user identity.
        self.client.get("/902504/auth")
        for path in (self.env.data / "sessions").glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))["data"]
            self.assertNotIn("user_student_id", data)

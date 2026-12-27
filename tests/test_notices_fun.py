"""Notice board API, XSS sanitisation, IP rules and class-space submissions."""
from __future__ import annotations

import json

from tests.support import AppEnv, AppTestCase, DEFAULT_PASSWORD, LEGACY_PASSWORD, fetch_csrf, login


class NoticeTests(AppTestCase):
    def _token(self):
        return fetch_csrf(self.client, "/notice")

    def _post(self, action: str, payload: dict, token: str | None = None, **headers):
        headers = {"X-CSRF-Token": token or self._token(), **headers}
        return self.client.post(f"/notice/api?action={action}", json=payload, headers=headers)

    def test_get_returns_sanitised_existing_notices(self):
        response = self.client.get("/notice/api?action=get")
        self.assertEqual(response.status_code, 200)
        notices = response.get_json()
        self.assertEqual(len(notices), 1)
        content = notices[0]["content"]
        self.assertIn("<b>安全</b>", content)
        self.assertIn("第二行", content)
        self.assertNotIn("<script", content)
        self.assertNotIn("alert(1)", content)

    def test_add_and_edit_require_csrf(self):
        payload = {"title": "无令牌", "author": "老师", "content": "内容", "cat": "通知"}
        response = self.client.post("/notice/api?action=add", json=payload)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.client.get("/notice/api?action=get").get_json()), 1)

        response = self._post("add", payload)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        notice = data["notice"]
        self.assertTrue(notice["id"].startswith("notice_"))
        self.assertIn("T", notice["date"])
        self.assertEqual(len(self.client.get("/notice/api?action=get").get_json()), 2)

    def test_add_sanitises_html_and_blocks_dangerous_links(self):
        payload = {
            "title": "安全测试",
            "author": "老师",
            "content": (
                '<b>加粗</b><script>alert(1)</script>'
                '<img src="x" onerror="alert(2)">'
                '<a href="javascript:alert(3)" onclick="alert(4)">链接</a>'
                '<a href="https://example.com" target="_blank">外链</a>'
                "<iframe src='https://evil.example'></iframe>"
                "\n第二行"
            ),
            "cat": "",
        }
        response = self._post("add", payload)
        self.assertEqual(response.status_code, 200)
        content = response.get_json()["notice"]["content"]
        self.assertIn("<b>加粗</b>", content)
        self.assertIn("链接", content)
        self.assertIn("外链", content)
        self.assertIn("第二行", content)
        self.assertNotIn("<script", content)
        self.assertNotIn("alert(", content)
        self.assertNotIn("onerror", content)
        self.assertNotIn("onclick", content)
        self.assertNotIn("javascript:", content)
        self.assertNotIn("<iframe", content)
        self.assertIn('rel="noopener noreferrer"', content)
        self.assertEqual(response.get_json()["notice"]["cat"], "未分类")

    def test_script_only_content_is_rejected(self):
        payload = {"title": "空内容", "author": "老师", "content": "<script>alert(1)</script>"}
        response = self._post("add", payload)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["success"])

    def test_validation_errors(self):
        cases = [
            {"title": "", "author": "老师", "content": "内容"},
            {"title": "标题", "author": "", "content": "内容"},
            {"title": "标题", "author": "老师", "content": ""},
            {"title": "x" * 121, "author": "老师", "content": "内容"},
            {"title": "标题", "author": "老师", "content": "x" * 5001},
        ]
        for payload in cases:
            with self.subTest(payload=list(payload.keys())):
                response = self._post("add", payload)
                self.assertEqual(response.status_code, 400)
                self.assertFalse(response.get_json()["success"])

    def test_edit_updates_notice_and_unknown_id_is_404(self):
        original = self.client.get("/notice/api?action=get").get_json()[0]
        payload = {
            "id": original["id"],
            "title": "修改后的标题",
            "author": "老师",
            "content": "<b>修改后的内容</b>",
            "cat": "新分类",
        }
        response = self._post("edit", payload)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["notice"]["title"], "修改后的标题")
        notices = self.client.get("/notice/api?action=get").get_json()
        self.assertEqual(notices[0]["content"], "<b>修改后的内容</b>")
        self.assertEqual(notices[0]["cat"], "新分类")

        payload["id"] = "notice-missing"
        response = self._post("edit", payload)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.get_json()["success"])

    def test_invalid_action_and_malformed_json(self):
        token = self._token()
        response = self.client.post("/notice/api?action=drop", json={}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/notice/api?action=add",
            data="not-json",
            content_type="application/json",
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 400)

    def test_notice_edit_ip_block_cannot_be_spoofed_with_forwarded_for(self):
        (self.env.data / "ips.json").write_text(
            json.dumps({"banned_ips": [], "禁止编辑公告": ["127.0.0.1"], "admin_ips": []}),
            encoding="utf-8",
        )
        payload = {"title": "被禁止", "author": "老师", "content": "内容"}
        response = self._post("add", payload, **{"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.get_json()["success"])
        self.assertEqual(len(self.client.get("/notice/api?action=get").get_json()), 1)

    def test_banned_ip_blocks_requests_and_forwarded_header_is_not_trusted(self):
        (self.env.data / "ips.json").write_text(
            json.dumps({"banned_ips": ["127.0.0.1"], "禁止编辑公告": [], "admin_ips": []}),
            encoding="utf-8",
        )
        response = self.client.get("/", headers={"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(response.status_code, 403)
        self.assertIn("禁止访问", response.get_data(as_text=True))

    def test_trusted_proxy_forwarded_for_is_used(self):
        env = AppEnv(config_overrides={"TRUSTED_PROXIES": "127.0.0.1"})
        try:
            (env.data / "ips.json").write_text(
                json.dumps({"banned_ips": ["8.8.8.8"], "禁止编辑公告": [], "admin_ips": []}),
                encoding="utf-8",
            )
            client = env.app.test_client()
            self.assertEqual(client.get("/").status_code, 200)
            response = client.get("/", headers={"X-Forwarded-For": "8.8.8.8"})
            self.assertEqual(response.status_code, 403)
            response = client.get("/", headers={"X-Forwarded-For": "8.8.8.8, 127.0.0.1"})
            self.assertEqual(response.status_code, 403)
        finally:
            env.close()

    def test_notice_write_rate_limit(self):
        env = AppEnv(config_overrides={"NOTICE_WRITE_MAX": 2, "NOTICE_WRITE_WINDOW": 600})
        try:
            client = env.app.test_client()
            token = fetch_csrf(client, "/notice")
            headers = {"X-CSRF-Token": token}
            for index in range(2):
                response = client.post(
                    "/notice/api?action=add",
                    json={"title": f"公告{index}", "author": "老师", "content": "内容"},
                    headers=headers,
                )
                self.assertEqual(response.status_code, 200)
            response = client.post(
                "/notice/api?action=add",
                json={"title": "第三条", "author": "老师", "content": "内容"},
                headers=headers,
            )
            self.assertEqual(response.status_code, 429)
        finally:
            env.close()


class FunContentTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.token = fetch_csrf(self.client, "/902504/submit")

    def _submit(self, content: str, anonymous: bool = False, client=None):
        client = client or self.client
        token = self.token if client is self.client else fetch_csrf(client, "/902504/submit")
        data = {"content": content, "csrf_token": token}
        if anonymous:
            data["anonymous"] = "on"
        return client.post("/902504/submit", data=data)

    def _submissions(self):
        path = self.env.data / "logs" / "input.log"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    def test_submit_is_sanitised_and_anonymous_identity_is_hidden(self):
        response = self._submit(
            '<b>加粗内容</b><script>alert(1)</script><img src=x onerror=alert(2)><u>下划线</u>',
            anonymous=True,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/902504/view")
        stored = self._submissions()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["student_id"], "S001")  # audit data kept for owner
        self.assertTrue(stored[0]["anonymous"])

        html = self.client.get("/902504/view").get_data(as_text=True)
        self.assertIn("匿名", html)
        self.assertNotIn("S001", html)
        # Inspect the rendered submission card (the only place raw content is
        # stored for the owner's delete form is an escaped hidden input).
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        card = soup.select_one(".submission-card")
        self.assertIsNotNone(card)
        card_html = str(card)
        self.assertIn("<b>加粗内容</b>", card_html)
        self.assertIn("<u>下划线</u>", card_html)
        self.assertIn("匿名", card_html)
        self.assertNotIn("测试学生", card_html)
        content_div = card.select_one(".submission-content")
        rendered = str(content_div)
        self.assertNotIn("<script", rendered)
        self.assertNotIn("alert(", rendered)
        self.assertNotIn("onerror", rendered)
        self.assertNotIn("<img", rendered)
        # Even the raw copy in the hidden input is HTML-escaped, never live markup.
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_empty_and_oversized_content_rejected(self):
        response = self._submit("   ")
        self.assertEqual(response.status_code, 200)
        self.assertIn("内容不能为空", response.get_data(as_text=True))
        response = self._submit("x" * 1601)
        self.assertEqual(response.status_code, 200)
        self.assertIn("不能超过1600", response.get_data(as_text=True))
        self.assertEqual(self._submissions(), [])

    def test_submit_requires_csrf(self):
        response = self.client.post("/902504/submit", data={"content": "无令牌"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self._submissions(), [])

    def test_rate_limit_30_seconds(self):
        self.assertEqual(self._submit("第一次").status_code, 302)
        response = self._submit("第二次")
        self.assertEqual(response.status_code, 200)
        self.assertIn("间隔至少30秒", response.get_data(as_text=True))
        self.assertEqual(len(self._submissions()), 1)

    def test_24_hour_limit(self):
        from datetime import datetime, timedelta

        entries = []
        for index in range(15):
            moment = datetime.now() - timedelta(minutes=5, seconds=index)
            entries.append(
                {
                    "timestamp": moment.strftime("%Y-%m-%d %H:%M:%S"),
                    "content": f"历史{index}",
                    "name": "测试学生",
                    "student_id": "S001",
                    "ip_address": "127.0.0.1",
                    "anonymous": False,
                }
            )
        (self.env.data / "logs" / "input.log").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        response = self._submit("超过上限")
        self.assertEqual(response.status_code, 200)
        self.assertIn("上限", response.get_data(as_text=True))
        self.assertEqual(len(self._submissions()), 15)

    def test_non_owner_cannot_delete_and_owner_can(self):
        self._submit("S001 的内容")
        entry = self._submissions()[0]

        other = self.env.app.test_client()
        other.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        self.assertEqual(login(other, "另一学生", "S002", DEFAULT_PASSWORD).status_code, 302)
        token = fetch_csrf(other, "/902504/view")
        html = other.get("/902504/view").get_data(as_text=True)
        self.assertIn("S001 的内容", html)
        self.assertNotIn("delete_input", html)  # delete form is not rendered for non-owner
        response = other.post(
            "/902504/delete_input",
            data={"timestamp": entry["timestamp"], "content": entry["content"], "csrf_token": token},
            environ_base={"REMOTE_ADDR": "203.0.113.5"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self._submissions()), 1)

        # Non-admin can submit and delete their own entry.
        other.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        token = fetch_csrf(other, "/902504/submit")
        response = other.post(
            "/902504/submit",
            data={"content": "S002 自己的内容", "csrf_token": token},
            environ_base={"REMOTE_ADDR": "203.0.113.5"},
        )
        self.assertEqual(response.status_code, 302)
        own = [item for item in self._submissions() if item["student_id"] == "S002"][0]
        token = fetch_csrf(other, "/902504/view")
        response = other.post(
            "/902504/delete_input",
            data={"timestamp": own["timestamp"], "content": own["content"], "csrf_token": token},
            environ_base={"REMOTE_ADDR": "203.0.113.5"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self._submissions()), 1)

        # Admin (direct localhost) can delete someone else's entry.
        html = self.client.get("/902504/view").get_data(as_text=True)
        self.assertIn("delete_input", html)
        token = fetch_csrf(self.client, "/902504/view")
        response = self.client.post(
            "/902504/delete_input",
            data={"timestamp": entry["timestamp"], "content": entry["content"], "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._submissions(), [])

    def test_delete_requires_csrf(self):
        self._submit("待删除")
        entry = self._submissions()[0]
        response = self.client.post(
            "/902504/delete_input",
            data={"timestamp": entry["timestamp"], "content": entry["content"]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self._submissions()), 1)

    def test_view_only_lists_all_and_is_login_protected(self):
        anonymous = self.env.app.test_client()
        self.assertEqual(anonymous.get("/902504/view").status_code, 302)
        self.assertEqual(self.client.get("/902504/view").status_code, 200)

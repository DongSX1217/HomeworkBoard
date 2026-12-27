"""Public pages, shared layout, public asset allow-list and error handling."""
from __future__ import annotations

import re
from unittest import mock

from tests.support import AppTestCase

PUBLIC_PAGES = [
    "/",
    "/home",
    "/notice",
    "/clock",
    "/countdown",
    "/class_schedule",
    "/image",
    "/new-year",
    "/new-year/",
    "/new-year/charades",
    "/new-year/whisper-game",
    "/902504/auth",
    "/healthz",
]

ALLOWED_PUBLIC_ASSETS = {
    "css/basic.css",
    "css/app.css",
    "js/app.js",
    "favicon.ico",
}


class PublicPageTests(AppTestCase):
    def assert_shared_layout(self, html: str):
        self.assertIn("人大附中三亚学校高二年级", html)
        self.assertIn('class="nav-menu"', html)
        self.assertIn("<footer>", html)
        self.assertIn('name="csrf-token"', html)

    def test_public_pages_render_with_shared_layout(self):
        for path in PUBLIC_PAGES:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                if path == "/healthz":
                    continue
                html = response.get_data(as_text=True)
                self.assert_shared_layout(html)

    def test_public_pages_reference_only_public_static_assets(self):
        for path in PUBLIC_PAGES:
            if path == "/healthz":
                continue
            with self.subTest(path=path):
                response = self.client.get(path)
                html = response.get_data(as_text=True)
                refs = set(re.findall(r'(?:src|href)="(/static/[^"?#]+)', html))
                for ref in refs:
                    rel = ref[len("/static/"):]
                    self.assertIn(rel, ALLOWED_PUBLIC_ASSETS, f"{path} references protected asset {ref}")

    def test_homepage_marks_homework_maintenance_and_login_entry(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("维护中", html)
        self.assertIn("/homework", html)
        self.assertIn("班级空间登录", html)
        self.assertIn("/902504/auth", html)

    def test_auth_page_does_not_leak_or_echo_passwords(self):
        response = self.client.get("/902504/auth")
        html = response.get_data(as_text=True)
        self.assertIn('name="password"', html)
        self.assertIn('name="next"', html)
        self.assertIn("0000", html)
        self.assertNotIn("legacy123", html)
        self.assertNotIn("241217", html)

    def test_news_api_success_and_failure(self):
        payload = {"status": "success", "result": {"head_news": [{"title": "头条", "url": "https://news.cn/x"}]}}
        with mock.patch.object(self.env.services.news, "get_headline", return_value=payload):
            response = self.client.get("/api/news")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["news_title"], "头条")
        with mock.patch.object(self.env.services.news, "get_headline", return_value={"status": "error", "message": "获取新闻失败"}):
            response = self.client.get("/api/news")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "error")

    def test_favicon(self):
        self.assertEqual(self.client.get("/favicon.ico").status_code, 200)

    def test_404_and_405_are_friendly_and_do_not_leak(self):
        response = self.client.get("/definitely-not-a-page")
        self.assertEqual(response.status_code, 404)
        html = response.get_data(as_text=True)
        self.assertIn("页面不存在", html)
        self.assertIn('class="nav-menu"', html)
        self.assertNotIn("Traceback", html)
        self.assertNotIn("jinja2", html.lower())

        response = self.client.post("/notice")
        self.assertEqual(response.status_code, 405)
        self.assertIn("请求方式不支持", response.get_data(as_text=True))

    def test_api_404_is_json(self):
        response = self.client.get("/api/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.is_json)
        self.assertFalse(response.get_json()["success"])

    def test_security_headers_on_public_and_private_pages(self):
        for path in ("/", "/902504/auth", "/notice"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")
                self.assertEqual(response.headers.get("Referrer-Policy"), "same-origin")
                self.assertIn("frame-ancestors 'self'", response.headers.get("Content-Security-Policy", ""))
        login_response = self.client.get("/902504/auth")
        self.assertEqual(login_response.headers.get("Cache-Control"), "no-store")

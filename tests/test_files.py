"""Static-file protection, file browser/preview/download and upload safety."""
from __future__ import annotations

import io
from pathlib import Path

from tests.support import AppTestCase, LEGACY_PASSWORD, fetch_csrf, login, logout


class StaticProtectionTests(AppTestCase):
    def test_public_assets_are_anonymous_but_everything_else_is_not(self):
        for path in ("/static/css/basic.css", "/static/css/app.css", "/static/js/app.js", "/static/favicon.ico"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")

        blocked = [
            "/static/css/hidden.css",
            "/static/js/homework.js",
            "/static/js/protected.js",
            "/static/fontawesome-free-6.4.0-web/all.min.css",
            "/static/file/secret.txt",
            "/static/uploads/existing.txt",
            "/static/课表/1007.png",
        ]
        for path in blocked:
            with self.subTest(path=path):
                document = self.client.get(path, headers={"Accept": "text/html", "Sec-Fetch-Dest": "document"})
                self.assertEqual(document.status_code, 302, path)
                self.assertIn("/902504/auth?next=", document.headers["Location"])
                asset = self.client.get(path, headers={"Accept": "*/*"})
                self.assertEqual(asset.status_code, 401, path)

    def test_file_area_entrypoints_require_login(self):
        for path in (
            "/file",
            "/file?path=file",
            "/files/view/file/secret.txt",
            "/files/raw/file/secret.txt",
            "/files/download/file/secret.txt",
            "/api/files",
            "/api/files?path=file",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                if path.startswith("/api/"):
                    self.assertEqual(response.status_code, 401)
                    self.assertTrue(response.is_json)
                else:
                    self.assertEqual(response.status_code, 302)
                    self.assertIn("/902504/auth?next=", response.headers["Location"])

    def test_login_next_returns_to_requested_protected_file(self):
        response = self.client.get(
            "/files/download/file/secret.txt",
            headers={"Accept": "text/html", "Sec-Fetch-Dest": "document"},
        )
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        token = self.client.get(location).get_data(as_text=True)
        import re

        csrf = re.search(r'name="csrf-token" content="([^"]+)"', token).group(1)
        response = self.client.post(
            "/902504/auth",
            data={
                "name": "测试学生",
                "student_id": "S001",
                "password": LEGACY_PASSWORD,
                "csrf_token": csrf,
                "next": "/files/download/file/secret.txt",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/files/download/file/secret.txt")
        self.assertEqual(self.client.get("/files/download/file/secret.txt").status_code, 200)


class FileBrowserTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)

    def test_browser_lists_entire_static_root_and_subdirectories(self):
        html = self.client.get("/file").get_data(as_text=True)
        self.assertIn("文件中心", html)
        self.assertIn("整个 static 目录", html)
        for folder in ("css", "file", "uploads", "课表", "fontawesome-free-6.4.0-web"):
            self.assertIn(folder, html)

        html = self.client.get("/file?path=file").get_data(as_text=True)
        for name in ("secret.txt", "sample.html", "report.docx", "notes.json", "photo.png", "empty"):
            self.assertIn(name, html)
        self.assertIn("TOP-SECRET-FILE", self.client.get("/files/view/file/secret.txt").get_data(as_text=True))

        data = self.client.get("/api/files?path=file").get_json()
        names = {item["name"] for item in data}
        self.assertTrue({"secret.txt", "sample.html", "report.docx"} <= names)
        directory = next(item for item in data if item["name"] == "empty")
        self.assertEqual(directory["type"], "directory")

    def test_download_headers_and_content(self):
        response = self.client.get("/files/download/file/secret.txt")
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers.get("Content-Disposition", ""))
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")
        self.assertEqual(
            response.get_data(as_text=True).replace("\r\n", "\n"), "TOP-SECRET-FILE\nsecond line\n"
        )

    def test_text_json_image_pdf_docx_and_html_previews(self):
        text_html = self.client.get("/files/view/file/secret.txt").get_data(as_text=True)
        self.assertIn("TOP-SECRET-FILE", text_html)
        self.assertIn("second line", text_html)
        self.assertIn("下载文件", text_html)

        json_html = self.client.get("/files/view/file/notes.json").get_data(as_text=True)
        self.assertIn("hello", json_html)

        image_html = self.client.get("/files/view/file/photo.png").get_data(as_text=True)
        self.assertIn("<img", image_html)
        self.assertIn("/files/raw/file/photo.png", image_html)

        pdf_html = self.client.get("/files/view/file/doc.pdf").get_data(as_text=True)
        self.assertIn("<iframe", pdf_html)

        docx_html = self.client.get("/files/view/file/report.docx").get_data(as_text=True)
        self.assertIn("暂不支持在线预览", docx_html)

        html_preview = self.client.get("/files/view/file/sample.html").get_data(as_text=True)
        self.assertIn("HTML 源码", html_preview)
        self.assertIn("sandbox", html_preview)
        from bs4 import BeautifulSoup

        preview_soup = BeautifulSoup(html_preview, "html.parser")
        source_blocks = [pre.get_text() for pre in preview_soup.select("pre.code-block")]
        self.assertTrue(any("alert('xss')" in block for block in source_blocks))
        # Only the shared app.js may be a real script; the uploaded HTML is never
        # injected as executable markup into the preview page.
        extra_scripts = [
            script for script in preview_soup.select("script")
            if script.get("src") != "/static/js/app.js"
        ]
        self.assertEqual(extra_scripts, [])

    def test_raw_html_and_svg_are_sandboxed(self):
        for path in ("/files/raw/file/sample.html", "/files/raw/file/unsafe.svg"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                csp = response.headers.get("Content-Security-Policy", "")
                self.assertIn("sandbox", csp)
                self.assertNotIn("allow-scripts", csp)
                self.assertNotIn("allow-same-origin", csp)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")

    def test_static_protected_files_are_served_after_login(self):
        for path in ("/static/file/secret.txt", "/static/uploads/existing.txt", "/static/课表/1007.png"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")

    def test_direct_static_html_and_svg_are_sandboxed_too(self):
        for path in ("/static/file/sample.html", "/static/file/unsafe.svg"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                csp = response.headers.get("Content-Security-Policy", "")
                self.assertIn("sandbox", csp)
                self.assertNotIn("allow-scripts", csp)
                self.assertNotIn("allow-same-origin", csp)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")

    def test_logout_removes_file_access(self):
        self.assertEqual(self.client.get("/static/file/secret.txt").status_code, 200)
        logout(self.client)
        response = self.client.get("/static/file/secret.txt", headers={"Accept": "*/*"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/file").status_code, 302)

    def test_path_traversal_and_bad_paths_are_rejected(self):
        bad_paths = [
            "/file?path=../data",
            "/file?path=file/../../data",
            "/file?path=file/../file/secret.txt",
            "/api/files?path=../data",
            "/files/view/..%2F..%2Fdata%2Fstudents.json",
            "/files/download/..%2F..%2Fdata%2Fstudents.json",
            "/files/raw/C:%5CWindows%5Cwin.ini",
            "/files/view/file/..%5C..%5Cdata/students.json",
            "/files/download/does-not-exist.txt",
            "/files/view/file",
        ]
        for path in bad_paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertIn(response.status_code, (400, 404), path)
                if path.startswith("/api/"):
                    self.assertTrue(response.is_json)
                # Data files (students.json etc.) must never appear in the response.
                self.assertNotIn('"student_id"', response.get_data(as_text=True))
                self.assertNotIn("S003", response.get_data(as_text=True))


class UploadTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.token = fetch_csrf(self.client, "/902504/upload")

    def _upload(self, filename: str, content: bytes, upload_path: str = "docs/", **headers):
        data = {
            "csrf_token": self.token,
            "upload_path": upload_path,
            "file": (io.BytesIO(content), filename),
        }
        hdrs = {"X-Requested-With": "XMLHttpRequest"}
        hdrs.update(headers)
        return self.client.post(
            "/902504/upload", data=data, content_type="multipart/form-data", headers=hdrs
        )

    def test_upload_requires_login_and_csrf(self):
        anonymous = self.env.app.test_client()
        response = anonymous.post(
            "/902504/upload",
            data={"file": (io.BytesIO(b"x"), "x.txt")},
            content_type="multipart/form-data",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.is_json)

        response = self.client.post(
            "/902504/upload",
            data={"upload_path": "docs/", "file": (io.BytesIO(b"x"), "x.txt")},
            content_type="multipart/form-data",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.is_json)

    def test_upload_success_is_confined_to_uploads_and_visible_in_file_center(self):
        response = self._upload("测试 资料.txt", "上传内容-123".encode("utf-8"), "docs/2026/")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"], payload)
        self.assertTrue(payload["path"].startswith("uploads/docs/2026/"))
        saved = self.env.static / payload["path"]
        self.assertTrue(saved.exists())
        self.assertEqual(saved.read_text(encoding="utf-8"), "上传内容-123")
        self.assertTrue(payload["url"].startswith("/files/view/"))

        logout(self.client)
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        listing = self.client.get("/file?path=uploads/docs/2026").get_data(as_text=True)
        self.assertIn("测试 资料.txt", listing)
        self.assertEqual(self.client.get(payload["url"]).status_code, 200)

    def test_path_traversal_is_rejected_or_confined(self):
        response = self._upload("evil.txt", b"evil", "../../outside/")
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.env.root / "outside").exists())
        self.assertFalse((self.env.static.parent / "outside").exists())

        response = self._upload("evil.txt", b"evil", "docs/../../outside/")
        self.assertEqual(response.status_code, 400)

        # A traversal-style filename is reduced to a safe basename inside uploads/.
        response = self._upload("../../evil name<script>.txt", b"safe-name")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"], payload)
        self.assertTrue(payload["path"].startswith("uploads/"))
        self.assertNotIn("..", payload["path"])
        self.assertNotIn("<", payload["path"])
        self.assertTrue((self.env.static / payload["path"]).exists())
        self.assertFalse((self.env.static.parent / "evil name_script_.txt").exists())

    def test_duplicate_names_get_suffix(self):
        first = self._upload("same.txt", b"one").get_json()
        second = self._upload("same.txt", b"two").get_json()
        self.assertEqual(first["filename"], "same.txt")
        self.assertEqual(second["filename"], "same_1.txt")
        self.assertEqual((self.env.static / second["path"]).read_bytes(), b"two")

    def test_oversized_upload_is_rejected_without_saving(self):
        response = self._upload("big.bin", b"x" * (2 * 1024 * 1024 + 10), "")
        self.assertEqual(response.status_code, 413)
        payload = response.get_json()
        self.assertFalse(payload["success"])
        self.assertIn("限制", payload["message"])
        self.assertFalse(any(self.env.static.glob("uploads/big*.bin")))

    def test_normal_form_upload_redirects_with_flash(self):
        data = {
            "csrf_token": self.token,
            "upload_path": "",
            "file": (io.BytesIO(b"normal-form"), "normal.txt"),
        }
        response = self.client.post("/902504/upload", data=data, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/902504/upload")
        page = self.client.get("/902504/upload").get_data(as_text=True)
        self.assertIn("文件上传成功", page)

    def test_normal_form_upload_accepts_multiple_files(self):
        data = {
            "csrf_token": self.token,
            "upload_path": "batch/",
            "file": [
                (io.BytesIO(b"one"), "first.txt"),
                (io.BytesIO(b"two"), "second.txt"),
            ],
        }
        response = self.client.post("/902504/upload", data=data, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 302)
        page = self.client.get("/902504/upload").get_data(as_text=True)
        self.assertIn("共成功上传 2 个文件", page)
        self.assertEqual((self.env.static / "uploads/batch/first.txt").read_bytes(), b"one")
        self.assertEqual((self.env.static / "uploads/batch/second.txt").read_bytes(), b"two")

    def test_upload_page_supports_multiple_files(self):
        page = self.client.get("/902504/upload").get_data(as_text=True)
        self.assertIn('id="file" name="file" multiple', page)

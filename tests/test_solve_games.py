"""Question-solving SSE API and New Year game AI endpoints."""
from __future__ import annotations

import base64
import io
from unittest import mock

from homeworkboard.services.games import GamesError
from tests.support import AppEnv, AppTestCase, LEGACY_PASSWORD, fetch_csrf, login

# 1x1 transparent PNG.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class SolveTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.token = fetch_csrf(self.client, "/902504/solve")
        self.headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": self.token}

    def test_solve_page_renders(self):
        response = self.client.get("/902504/solve")
        self.assertEqual(response.status_code, 200)
        self.assertIn("题目解析", response.get_data(as_text=True))
        self.assertIn("/902504/api/solve", response.get_data(as_text=True))

    def test_text_only_solve_streams_result(self):
        with mock.patch.object(self.env.services.ai, "openai", return_value="答案与易错答案") as mocked:
            response = self.client.post(
                "/902504/api/solve",
                data={"text": "1+1=?", "csrf_token": self.token},
                headers=self.headers,
            )
            # SSE generators are consumed lazily by the test client; consume while
            # the mock is active so the stream is generated during this block.
            body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content_type.startswith("text/event-stream"))
        self.assertIn("event: step", body)
        self.assertIn('"status": "skipped"', body)
        self.assertIn("答案与易错答案", body)
        self.assertIn("event: done", body)
        self.assertEqual(mocked.call_count, 1)

    def test_image_solve_runs_ocr_then_generation(self):
        with mock.patch.object(self.env.services.ai, "openai", side_effect=["识别出的题目文字", "最终答案"]) as mocked:
            response = self.client.post(
                "/902504/api/solve",
                data={"text": "", "image": (io.BytesIO(PNG_1X1), "question.png"), "csrf_token": self.token},
                content_type="multipart/form-data",
                headers=self.headers,
            )
            body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("识别出的题目文字", body)
        self.assertIn("最终答案", body)
        self.assertEqual(mocked.call_count, 2)

    def test_upstream_error_is_generic(self):
        with mock.patch.object(self.env.services.ai, "openai", side_effect=RuntimeError("SECRET-UPSTREAM")):
            response = self.client.post(
                "/902504/api/solve",
                data={"text": "题目", "csrf_token": self.token},
                headers=self.headers,
            )
            body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("生成失败", body)
        self.assertNotIn("SECRET-UPSTREAM", body)

    def test_validation_errors(self):
        response = self.client.post(
            "/902504/api/solve", data={"text": "", "csrf_token": self.token}, headers=self.headers
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.is_json)
        self.client.post(
            "/902504/api/solve", data={"text": "题目", "csrf_token": self.token}, headers=self.headers
        )
        response = self.client.post(
            "/902504/api/solve",
            data={"text": "", "image": (io.BytesIO(b"not an image"), "evil.exe"), "csrf_token": self.token},
            content_type="multipart/form-data",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("仅支持", response.get_json()["error"])

    def test_csrf_required(self):
        response = self.client.post(
            "/902504/api/solve", data={"text": "题目"}, headers={"X-Requested-With": "XMLHttpRequest"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.is_json)

    def test_legacy_api_is_protected(self):
        anonymous = self.env.app.test_client()
        response = anonymous.post("/api/solve", data={"text": "x"})
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.is_json)


class SolveRateLimitTests(AppTestCase):
    config_overrides = {"SOLVE_RATE_MAX": 2, "SOLVE_RATE_WINDOW": 300}

    def test_solve_rate_limit(self):
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        token = fetch_csrf(self.client, "/902504/solve")
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        with mock.patch.object(self.env.services.ai, "openai", return_value="ok"):
            for _ in range(2):
                response = self.client.post("/902504/api/solve", data={"text": "题"}, headers=headers)
                self.assertEqual(response.status_code, 200)
            response = self.client.post("/902504/api/solve", data={"text": "题"}, headers=headers)
        self.assertEqual(response.status_code, 429)
        self.assertIn("请求过于频繁", response.get_json()["error"])


class GamesTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.token = fetch_csrf(self.client, "/new-year")
        self.games = self.env.services.games

    def test_pages_render(self):
        for path in ("/new-year", "/new-year/charades", "/new-year/whisper-game"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn('class="nav-menu"', response.get_data(as_text=True))

    def test_ai_words_success_and_error(self):
        with mock.patch.object(self.games, "generate_word", return_value="测试词"):
            response = self.client.get("/new-year/api/ai-words")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["word"], "测试词")
        self.assertEqual(response.get_json()["status"], 200)

        with mock.patch.object(self.games, "generate_word", side_effect=GamesError("AI 服务暂时不可用，请稍后重试。")):
            response = self.client.get("/new-year/api/ai-words")
        self.assertEqual(response.status_code, 503)
        self.assertIn("AI 服务暂时不可用", response.get_json()["error"])

    def test_clear_endpoints_require_csrf_and_work(self):
        with self.games._lock:
            self.games._words = ["a", "b"]
            self.games._sentences = ["句子1"]
        for path, payload_key, expected in (
            ("/new-year/api/clear-ai-words", "_words", 2),
            ("/new-year/api/clear-ai-sentences", "_sentences", 1),
        ):
            with self.subTest(path=path):
                response = self.client.post(path)
                self.assertEqual(response.status_code, 400)
                response = self.client.post(path, headers={"X-CSRF-Token": self.token})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["cleared_count"], expected)
                self.assertEqual(getattr(self.games, payload_key), [])

    def test_ai_check_success_and_validation(self):
        with mock.patch.object(self.games.ai, "openai", return_value="0.85"):
            response = self.client.post(
                "/new-year/api/ai-check",
                json={"original": "原始句子", "final": "传话后的句子"},
                headers={"X-CSRF-Token": self.token},
            )
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(response.get_json()["accuracy"], 0.85)
        self.assertEqual(response.get_json()["status"], "success")

        response = self.client.post(
            "/new-year/api/ai-check",
            json={"original": "", "final": "x"},
            headers={"X-CSRF-Token": self.token},
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.is_json)

        response = self.client.post(
            "/new-year/api/ai-check",
            json={"original": "a", "final": "b"},
        )
        self.assertEqual(response.status_code, 400)  # CSRF

    def test_ai_check_falls_back_to_local_similarity(self):
        with mock.patch.object(self.games.ai, "openai", side_effect=RuntimeError("upstream down")):
            response = self.client.post(
                "/new-year/api/ai-check",
                json={"original": "今天天气真好", "final": "今天天气真好"},
                headers={"X-CSRF-Token": self.token},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "fallback")
        self.assertAlmostEqual(payload["accuracy"], 1.0)

    def test_ai_generation_rate_limit(self):
        env = AppEnv(config_overrides={"AI_PUBLIC_RATE_MAX": 1, "AI_PUBLIC_RATE_WINDOW": 300})
        try:
            client = env.app.test_client()
            games = env.services.games
            with mock.patch.object(games, "generate_word", return_value="词"):
                first = client.get("/new-year/api/ai-words")
                second = client.get("/new-year/api/ai-words")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(second.status_code, 429)
            self.assertIn("请求过于频繁", second.get_json()["error"])
        finally:
            env.close()

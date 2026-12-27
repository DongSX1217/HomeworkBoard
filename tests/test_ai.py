"""AI chat and AI settings: privacy, elevation, history and rate limits."""
from __future__ import annotations

import json
from unittest import mock

from tests.support import (
    AppTestCase,
    DEFAULT_PASSWORD,
    EDIT_PASSWORD,
    LEGACY_PASSWORD,
    SEE_PASSWORD,
    fetch_csrf,
    login,
)


class AISettingsTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.token = fetch_csrf(self.client, "/902504/ai-settings")

    def _post(self, data: dict):
        payload = {"csrf_token": self.token, **data}
        return self.client.post("/902504/ai-settings", data=payload)

    def _settings_page(self) -> str:
        return self.client.get("/902504/ai-settings").get_data(as_text=True)

    def test_protected_prompt_and_qa_are_not_sent_before_verification(self):
        html = self._settings_page()
        self.assertIn("PRIVATE-PROMPT-CONTENT", html)
        self.assertNotIn("PUBLIC-SECRET-PROMPT", html)
        self.assertNotIn("QA-SECRET-ANSWER", html)
        self.assertNotIn("QA-SECRET-QUESTION", html)

    def test_wrong_see_password_is_rejected_and_rate_limited(self):
        for attempt in range(4):
            response = self._post({"action": "verify_password", "target": "public_prompt", "password": "wrong"})
            self.assertEqual(response.status_code, 302)
            page = self._settings_page()
            self.assertIn("密码错误", page)
            self.assertNotIn("PUBLIC-SECRET-PROMPT", page)
        response = self._post({"action": "verify_password", "target": "public_prompt", "password": "wrong"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("尝试次数过多", self._settings_page())

        # Even the correct password is blocked while locked out.
        response = self._post({"action": "verify_password", "target": "public_prompt", "password": SEE_PASSWORD})
        self.assertEqual(response.status_code, 302)
        page = self._settings_page()
        self.assertIn("尝试次数过多", page)
        self.assertNotIn("PUBLIC-SECRET-PROMPT", page)

    def test_view_verification_reveals_only_the_requested_section(self):
        self.assertEqual(
            self._post({"action": "verify_password", "target": "public_prompt", "password": SEE_PASSWORD}).status_code,
            302,
        )
        page = self._settings_page()
        self.assertIn("PUBLIC-SECRET-PROMPT", page)
        self.assertNotIn("QA-SECRET-ANSWER", page)
        self.assertNotIn("编辑密码验证成功", page)

        self.assertEqual(
            self._post({"action": "verify_password", "target": "qa", "password": SEE_PASSWORD}).status_code,
            302,
        )
        page = self._settings_page()
        self.assertIn("QA-SECRET-QUESTION", page)
        self.assertIn("QA-SECRET-ANSWER", page)

    def test_public_prompt_edit_requires_view_and_edit_verification(self):
        # View verification alone is insufficient.
        self._post({"action": "verify_password", "target": "public_prompt", "password": SEE_PASSWORD})
        response = self._post(
            {"action": "update_prompt", "prompt_type": "public", "system_prompt": "HACKED-PROMPT"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("编辑验证", self._settings_page())
        self.assertNotIn("HACKED-PROMPT", (self.env.data / "public_system_prompt.txt").read_text(encoding="utf-8"))

        # Wrong edit password fails; correct succeeds.
        self._post({"action": "verify_edit_password", "edit_password": "wrong-edit"})
        self.assertIn("编辑密码错误", self._settings_page())
        self.assertNotIn("HACKED-PROMPT", (self.env.data / "public_system_prompt.txt").read_text(encoding="utf-8"))

        self._post({"action": "verify_edit_password", "edit_password": EDIT_PASSWORD})
        self.assertIn("编辑密码验证成功", self._settings_page())
        response = self._post(
            {"action": "update_prompt", "prompt_type": "public", "system_prompt": "NEW-PUBLIC-PROMPT"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            (self.env.data / "public_system_prompt.txt").read_text(encoding="utf-8"), "NEW-PUBLIC-PROMPT"
        )
        self.assertIn("NEW-PUBLIC-PROMPT", self._settings_page())

        # Reset restores the default and is logged.
        response = self._post({"action": "reset_prompt", "prompt_type": "public"})
        self.assertEqual(response.status_code, 302)
        default = __import__("homeworkboard.services.ai", fromlist=["DEFAULT_SYSTEM_PROMPT"]).DEFAULT_SYSTEM_PROMPT
        self.assertEqual((self.env.data / "public_system_prompt.txt").read_text(encoding="utf-8"), default)
        log = (self.env.data / "logs" / "prompt.log").read_text(encoding="utf-8")
        self.assertIn("update_public_prompt", log)
        self.assertNotIn(SEE_PASSWORD, log)
        self.assertNotIn(EDIT_PASSWORD, log)

    def test_public_prompt_cannot_be_edited_without_view_verification_even_if_edit_verified(self):
        self._post({"action": "verify_edit_password", "edit_password": EDIT_PASSWORD})
        self._post({"action": "update_prompt", "prompt_type": "public", "system_prompt": "SHOULD-NOT-SAVE"})
        self.assertEqual(
            (self.env.data / "public_system_prompt.txt").read_text(encoding="utf-8"), "PUBLIC-SECRET-PROMPT"
        )
        self.assertIn("查看密码", self._settings_page())

    def test_qa_add_delete_requires_both_verifications(self):
        self._post({"action": "add_qa", "qa_question": "新问题", "qa_answer": "新答案"})
        self.assertIn("查看密码", self._settings_page())
        self._post({"action": "verify_password", "target": "qa", "password": SEE_PASSWORD})
        self._post({"action": "add_qa", "qa_question": "新问题", "qa_answer": "新答案"})
        self.assertIn("编辑验证", self._settings_page())
        self.assertEqual(len(self.env.read_json("qa_prompt.json")), 1)

        self._post({"action": "verify_edit_password", "edit_password": EDIT_PASSWORD})
        self._post({"action": "add_qa", "qa_question": "新问题", "qa_answer": "新答案"})
        qa = self.env.read_json("qa_prompt.json")
        self.assertEqual(len(qa), 2)
        new_qa = qa[-1]
        self.assertEqual(new_qa["question"], "新问题")
        self.assertGreater(new_qa["id"], 1)
        page = self._settings_page()
        self.assertIn("新问题", page)
        self.assertIn("新答案", page)

        self._post({"action": "delete_qa", "qa_id": str(new_qa["id"])})
        qa = self.env.read_json("qa_prompt.json")
        self.assertEqual([item["question"] for item in qa], ["QA-SECRET-QUESTION"])
        self.assertNotIn("新问题", self._settings_page())

    def test_private_prompt_can_be_updated_without_extra_elevation(self):
        response = self._post(
            {"action": "update_prompt", "prompt_type": "private", "system_prompt": "NEW-PRIVATE-PROMPT"}
        )
        self.assertEqual(response.status_code, 302)
        private_prompts = self.env.read_json("private_prompts.json")
        self.assertEqual(private_prompts["测试学生_S001"], "NEW-PRIVATE-PROMPT")
        # Legacy global fallback is left untouched for other users.
        self.assertEqual(
            (self.env.data / "system_prompt.txt").read_text(encoding="utf-8"), "PRIVATE-PROMPT-CONTENT"
        )
        self.assertIn("NEW-PRIVATE-PROMPT", self._settings_page())

    def test_private_prompt_is_isolated_per_user(self):
        self._post(
            {"action": "update_prompt", "prompt_type": "private", "system_prompt": "S001-PERSONAL-PROMPT"}
        )
        other = self.env.app.test_client()
        self.assertEqual(login(other, "另一学生", "S002", DEFAULT_PASSWORD).status_code, 302)
        page = other.get("/902504/ai-settings").get_data(as_text=True)
        self.assertIn("PRIVATE-PROMPT-CONTENT", page)
        self.assertNotIn("S001-PERSONAL-PROMPT", page)

        # A second user's edit does not affect the first user.
        token = fetch_csrf(other, "/902504/ai-settings")
        other.post(
            "/902504/ai-settings",
            data={
                "action": "update_prompt",
                "prompt_type": "private",
                "system_prompt": "S002-PERSONAL-PROMPT",
                "csrf_token": token,
            },
        )
        private_prompts = self.env.read_json("private_prompts.json")
        self.assertEqual(private_prompts["测试学生_S001"], "S001-PERSONAL-PROMPT")
        self.assertEqual(private_prompts["另一学生_S002"], "S002-PERSONAL-PROMPT")

        # Reset only resets the current user's prompt.
        token = fetch_csrf(other, "/902504/ai-settings")
        other.post(
            "/902504/ai-settings",
            data={"action": "reset_prompt", "prompt_type": "private", "csrf_token": token},
        )
        private_prompts = self.env.read_json("private_prompts.json")
        self.assertEqual(private_prompts["测试学生_S001"], "S001-PERSONAL-PROMPT")
        self.assertEqual(
            private_prompts["另一学生_S002"],
            __import__("homeworkboard.services.ai", fromlist=["DEFAULT_SYSTEM_PROMPT"]).DEFAULT_SYSTEM_PROMPT,
        )

    def test_ai_settings_post_requires_csrf(self):
        response = self.client.post(
            "/902504/ai-settings",
            data={"action": "verify_password", "target": "public_prompt", "password": SEE_PASSWORD},
        )
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("PUBLIC-SECRET-PROMPT", self._settings_page())


class AIChatTests(AppTestCase):
    def setUp(self):
        super().setUp()
        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.token = fetch_csrf(self.client, "/902504/ai-chat")
        self.ai = self.env.services.ai

    def _post(self, data: dict, *, ajax: bool = False, path: str = "/902504/ai-chat"):
        payload = {"csrf_token": self.token, **data}
        headers = {}
        if ajax:
            headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": self.token}
        return self.client.post(path, data=payload, headers=headers)

    def test_history_pages(self):
        private_html = self.client.get("/902504/ai-chat").get_data(as_text=True)
        self.assertIn("私人历史消息", private_html)
        self.assertNotIn("公共历史消息", private_html)
        public_html = self.client.get("/902504/ai-chat?type=public").get_data(as_text=True)
        self.assertIn("公共历史消息", public_html)
        self.assertIn("另一条公共消息", public_html)
        self.assertNotIn("私人历史消息", public_html)

    def test_private_send_non_ajax_calls_ai_and_stores_reply(self):
        with mock.patch.object(self.ai, "openai", return_value="AI答复内容") as mocked:
            response = self._post(
                {"action": "send_message", "message": "新问题", "chat_type": "private"}
            )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(mocked.called)
        messages = mocked.call_args.kwargs["messages"]
        self.assertEqual(messages[-1], {"role": "user", "content": "新问题"})
        self.assertNotIn("新问题", [m["content"] for m in messages[:-1]])  # no duplicate current message
        history = self.env.read_json("chat_history.json")["测试学生_S001"]
        self.assertEqual(history[-2]["content"], "新问题")
        self.assertEqual(history[-1]["content"], "AI答复内容")
        self.assertIn("AI答复内容", self.client.get("/902504/ai-chat").get_data(as_text=True))

    def test_private_chat_uses_users_personal_prompt(self):
        self.ai.save_system_prompt("PERSONAL-S001-PROMPT", is_public=False, user_identifier="测试学生_S001")
        with mock.patch.object(self.ai, "openai", return_value="ok") as mocked:
            self._post({"action": "send_message", "message": "你好", "chat_type": "private"})
        messages = mocked.call_args.kwargs["messages"]
        self.assertEqual(messages[0], {"role": "system", "content": "PERSONAL-S001-PROMPT"})

    def test_private_send_ajax_streams_and_saves(self):
        with mock.patch.object(self.ai, "openai_stream", side_effect=lambda messages: iter(["第一段", "第二段"])):
            response = self._post(
                {"action": "send_message", "message": "流式问题", "chat_type": "private"}, ajax=True
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content_type.startswith("text/event-stream"))
        body = response.get_data(as_text=True)
        self.assertIn("第一段", body)
        self.assertIn("第二段", body)
        self.assertIn("[DONE]", body)
        history = self.env.read_json("chat_history.json")["测试学生_S001"]
        self.assertEqual(history[-1]["content"], "第一段第二段")

    def test_stream_error_is_reported_without_leaking_exception(self):
        def boom(messages):
            raise RuntimeError("SECRET-UPSTREAM-DETAIL")

        with mock.patch.object(self.ai, "openai_stream", side_effect=boom):
            response = self._post(
                {"action": "send_message", "message": "触发错误", "chat_type": "private"}, ajax=True
            )
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("AI 服务暂时不可用", body)
        self.assertIn("[DONE]", body)
        self.assertNotIn("SECRET-UPSTREAM-DETAIL", body)
        history = self.env.read_json("chat_history.json")["测试学生_S001"]
        self.assertEqual(history[-1]["content"], "触发错误")  # user message kept, no fake assistant reply

    def test_private_rate_limit_3_per_minute(self):
        with mock.patch.object(self.ai, "openai_stream", side_effect=lambda messages: iter(["ok"])):
            for index in range(3):
                response = self._post(
                    {"action": "send_message", "message": f"消息{index}", "chat_type": "private"}, ajax=True
                )
                self.assertEqual(response.status_code, 200)
            response = self._post(
                {"action": "send_message", "message": "第四条", "chat_type": "private"}, ajax=True
            )
        self.assertEqual(response.status_code, 429)
        payload = response.get_json()
        self.assertIn("最多只能发送 3 条", payload["error"])
        self.assertIn("retry_after", payload)
        history = self.env.read_json("chat_history.json")["测试学生_S001"]
        self.assertNotIn("第四条", [item["content"] for item in history])

    def test_public_non_ai_message_is_rate_limited_and_does_not_call_ai(self):
        with mock.patch.object(self.ai, "openai", side_effect=AssertionError("AI must not be called")), mock.patch.object(
            self.ai, "openai_stream", side_effect=AssertionError("AI must not be called")
        ):
            response = self._post(
                {"action": "send_message", "message": "普通公共消息", "chat_type": "public"}, ajax=True
            )
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["refresh"])
            response = self._post(
                {"action": "send_message", "message": "第二分钟内的另一条", "chat_type": "public"}, ajax=True
            )
        self.assertEqual(response.status_code, 429)
        self.assertIn("非 AI 消息", response.get_json()["error"])
        public = self.env.read_json("public_chat_history.json")
        self.assertEqual([item["content"] for item in public].count("普通公共消息"), 1)
        self.assertEqual([item["content"] for item in public].count("第二分钟内的另一条"), 0)

    def test_public_at_ai_message_streams(self):
        with mock.patch.object(self.ai, "openai_stream", side_effect=lambda messages: iter(["公共AI回答"])):
            response = self._post(
                {"action": "send_message", "message": "@ai 公共提问", "chat_type": "public"}, ajax=True
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("公共AI回答", response.get_data(as_text=True))
        public = self.env.read_json("public_chat_history.json")
        self.assertEqual(public[-1]["role"], "assistant")
        self.assertEqual(public[-1]["content"], "公共AI回答")
        self.assertEqual(public[-2]["content"], "@ai 公共提问")

    def test_clear_public_only_own_messages_for_normal_user(self):
        other = self.env.app.test_client()
        other.environ_base["REMOTE_ADDR"] = "203.0.113.5"
        self.assertEqual(login(other, "另一学生", "S002", DEFAULT_PASSWORD).status_code, 302)
        token = fetch_csrf(other, "/902504/ai-chat?type=public")
        response = other.post(
            "/902504/ai-chat?type=public",
            data={
                "action": "clear_history",
                "chat_type": "public",
                "scope": "all",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        public = self.env.read_json("public_chat_history.json")
        self.assertEqual([item["name"] for item in public], ["测试学生"])  # admin-only scope=all was ignored

    def test_admin_can_clear_all_public_and_private_own_history(self):
        token = fetch_csrf(self.client, "/902504/ai-chat?type=public")
        response = self.client.post(
            "/902504/ai-chat?type=public",
            data={
                "action": "clear_history",
                "chat_type": "public",
                "scope": "all",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.env.read_json("public_chat_history.json"), [])
        self.assertEqual(len(self.env.read_json("chat_history.json")["测试学生_S001"]), 1)  # private untouched

        token = fetch_csrf(self.client, "/902504/ai-chat")
        response = self.client.post(
            "/902504/ai-chat",
            data={"action": "clear_history", "chat_type": "private", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.env.read_json("chat_history.json")["测试学生_S001"], [])

    def test_ai_chat_and_settings_require_login(self):
        anonymous = self.env.app.test_client()
        self.assertEqual(anonymous.get("/902504/ai-chat").status_code, 302)
        self.assertEqual(anonymous.get("/902504/ai-settings").status_code, 302)
        response = anonymous.post(
            "/902504/ai-chat?type=private",
            data={"action": "send_message", "message": "x", "chat_type": "private"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.is_json)

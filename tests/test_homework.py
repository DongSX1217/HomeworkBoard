"""Homework board: maintenance gate by default, restore via config."""
from __future__ import annotations

import json

from tests.support import (
    AppEnv,
    AppTestCase,
    CLEAR_PASSWORD,
    fetch_csrf,
)


class HomeworkMaintenanceTests(AppTestCase):
    def test_all_homework_pages_show_maintenance_notice(self):
        paths = [
            "/homework",
            "/homework/publish",
            "/homework/edit/1",
            "/homework/delete_confirm/1",
            "/submissions",
            "/label/edit",
            "/subjects",
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503, path)
                html = response.get_data(as_text=True)
                self.assertIn("暂停维护", html)
                self.assertIn('class="nav-menu"', html)
                self.assertIn("<footer>", html)

    def test_homework_apis_return_503_json_without_data(self):
        for path in ("/api/homework", "/api/subjects", "/api/global_words"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertTrue(response.is_json)
                payload = response.get_json()
                self.assertFalse(payload["success"])
                self.assertEqual(payload["status"], "maintenance")
                self.assertNotIn("第一条作业", json.dumps(payload, ensure_ascii=False))
                self.assertNotIn("语文", json.dumps(payload, ensure_ascii=False))

    def test_post_endpoints_return_503_and_do_not_modify_data(self):
        before = {
            name: (self.env.data / name).read_bytes()
            for name in ("submissions.json", "labels.json", "subjects.json", "global_words.json")
        }
        token = fetch_csrf(self.client, "/")
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        response = self.client.post(
            "/homework/clear/all", data={"password": CLEAR_PASSWORD}, headers=headers
        )
        self.assertEqual(response.status_code, 503)
        self.assertTrue(response.is_json)
        self.assertEqual(response.get_json()["status"], "maintenance")
        response = self.client.post(
            "/homework/publish",
            data={"subject": "语文", "content": "不应写入", "label_ids": ["1"]},
            headers=headers,
        )
        self.assertEqual(response.status_code, 503)
        response = self.client.post(
            "/homework/delete/1", data={"confirm": "1"}, headers=headers
        )
        self.assertEqual(response.status_code, 503)
        response = self.client.post(
            "/subjects",
            data={"action": "add_word", "new_word": "x", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 503)
        after = {name: (self.env.data / name).read_bytes() for name in before}
        self.assertEqual(before, after)

    def test_data_files_are_preserved_untouched(self):
        self.assertEqual(self.env.read_json("submissions.json")[0]["content"], "第一条作业")
        raw = (self.env.data / "submissions.json").read_bytes()
        self.client.get("/homework")
        self.assertEqual((self.env.data / "submissions.json").read_bytes(), raw)

    def test_homepage_links_to_maintenance_notice(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("维护中", html)
        self.assertIn("/homework", html)


class HomeworkRestoredTests(AppTestCase):
    homework_maintenance = False

    def _token(self, path: str = "/") -> str:
        return fetch_csrf(self.client, path)

    def test_restored_pages_render(self):
        for path in (
            "/homework",
            "/homework/publish",
            "/homework/edit/1",
            "/homework/delete_confirm/1",
            "/submissions",
            "/label/edit",
            "/subjects",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                html = response.get_data(as_text=True)
                self.assertIn('class="nav-menu"', html)
                self.assertNotIn("暂停维护", html)
        self.assertIn("第一条作业", self.client.get("/submissions").get_data(as_text=True))
        self.assertIn("通用词", self.client.get("/subjects").get_data(as_text=True))
        self.assertIn("必做", self.client.get("/label/edit").get_data(as_text=True))
        self.assertIn("语文", self.client.get("/api/subjects").get_json()[0]["name"])
        self.assertEqual(self.client.get("/api/homework").get_json()["labels"][0]["name"], "必做")
        self.assertEqual(self.client.get("/api/global_words").get_json(), ["通用词"])

    def test_homework_assets_are_public_only_after_restore(self):
        response = self.client.get("/static/js/homework.js")
        self.assertEqual(response.status_code, 200)
        # Other protected assets stay protected.
        blocked = self.client.get("/static/file/secret.txt", headers={"Accept": "*/*"})
        self.assertEqual(blocked.status_code, 401)

    def test_publish_confirm_flow_and_session_prefill(self):
        token = self._token()
        data = {
            "subject": "语文",
            "content": "确认流程作业",
            "label_ids": ["1", "2"],
            "deadline": "2026-12-31",
            "csrf_token": token,
        }
        response = self.client.post("/homework/publish", data=data)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("确认作业信息", html)
        self.assertIn("确认流程作业", html)
        self.assertIn("必做", html)
        self.assertEqual(len(self.env.read_json("submissions.json")), 2)  # not saved yet

        data["confirm"] = "1"
        response = self.client.post("/homework/publish", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/submissions")
        submissions = self.env.read_json("submissions.json")
        self.assertEqual(len(submissions), 3)
        new = submissions[-1]
        self.assertEqual(new["id"], 3)
        self.assertEqual(new["content"], "确认流程作业")
        self.assertEqual(new["labels"], ["必做", "选做"])
        self.assertEqual(new["label_ids"], [1, 2])
        self.assertEqual(new["deadline"], "2026-12-31")

        # Session prefill was cleared after success.
        page = self.client.get("/homework/publish").get_data(as_text=True)
        self.assertNotIn("确认流程作业", page)

    def test_publish_return_to_edit_keeps_session_data(self):
        token = self._token()
        response = self.client.post(
            "/homework/publish",
            data={
                "subject": "数学",
                "content": "返回修改的内容",
                "label_ids": ["2"],
                "deadline": "",
                "return_to_edit": "1",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/homework/publish", response.headers["Location"])
        self.assertIn("from_confirm=1", response.headers["Location"])
        page = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("返回修改的内容", page)
        self.assertIn("数学", page)

    def test_ajax_quick_publish_and_validation(self):
        token = self._token()
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        response = self.client.post(
            "/homework/publish",
            data={"subject": "数学", "content": "快捷布置作业", "label_ids": ["2"], "deadline": ""},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"], payload)
        submissions = self.env.read_json("submissions.json")
        self.assertEqual(submissions[-1]["content"], "快捷布置作业")
        self.assertEqual(submissions[-1]["labels"], ["选做"])

        before = len(submissions)
        response = self.client.post(
            "/homework/publish",
            data={"subject": "数学", "content": "x", "label_ids": [], "deadline": ""},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["success"])
        self.assertIn("2", payload["message"])
        self.assertEqual(len(self.env.read_json("submissions.json")), before)

    def test_publish_requires_csrf(self):
        response = self.client.post(
            "/homework/publish",
            data={"subject": "数学", "content": "无令牌不应写入", "label_ids": []},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.env.read_json("submissions.json")), 2)

    def test_edit_confirm_and_cancel_flow(self):
        token = self._token()
        data = {
            "subject": "英语",
            "content": "修改后的作业",
            "label_ids": ["8"],
            "deadline": "2027-01-01",
            "csrf_token": token,
        }
        response = self.client.post("/homework/edit/1", data=data)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("确认修改信息", html)
        self.assertIn("修改后的作业", html)
        self.assertEqual(self.env.read_json("submissions.json")[0]["content"], "第一条作业")

        # Cancel returns to edit form prefilled from session.
        response = self.client.post(
            "/homework/edit/1", data={**data, "return_to_edit": "1"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("from_confirm=1", response.headers["Location"])
        page = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("修改后的作业", page)
        self.assertIn("英语", page)

        # Confirm update.
        response = self.client.post("/homework/edit/1", data={**data, "confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/submissions")
        updated = self.env.read_json("submissions.json")[0]
        self.assertEqual(updated["subject"], "英语")
        self.assertEqual(updated["content"], "修改后的作业")
        self.assertEqual(updated["labels"], ["选做二"])
        self.assertEqual(updated["deadline"], "2027-01-01")

    def test_delete_flow(self):
        token = self._token()
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        response = self.client.post("/homework/delete/1", data={"confirm": "1"}, headers=headers)
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"], payload)
        self.assertNotIn(1, [item["id"] for item in self.env.read_json("submissions.json")])

        response = self.client.post("/homework/delete/999", data={"confirm": "1"}, headers=headers)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.get_json()["success"])

        # Without confirm a confirmation page is returned.
        response = self.client.post("/homework/delete/2", data={}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        self.assertIn("确认删除作业", response.get_data(as_text=True))
        self.assertIn(2, [item["id"] for item in self.env.read_json("submissions.json")])

    def test_clear_all_requires_correct_hash_and_everything_else_is_untouched(self):
        token = self._token()
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        response = self.client.post("/homework/clear/all", data={"password": "wrong"}, headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.get_json()["success"])
        self.assertEqual(len(self.env.read_json("submissions.json")), 2)

        response = self.client.post(
            "/homework/clear/all", data={"password": CLEAR_PASSWORD}, headers=headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        self.assertEqual(self.env.read_json("submissions.json"), [])
        self.assertEqual(self.env.read_json("labels.json")[0]["name"], "必做")

    def test_labels_management(self):
        token = self._token("/label/edit")
        response = self.client.post(
            "/label/edit",
            data={
                "action": "add",
                "new_label_name": "新标签",
                "new_label_color": "#123456",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("新标签", self.client.get("/label/edit").get_data(as_text=True))
        new_label = [label for label in self.env.read_json("labels.json") if label["name"] == "新标签"][0]
        self.assertEqual(new_label["color"], "#123456")
        self.assertGreater(new_label["id"], 8)

        response = self.client.post(
            "/label/edit",
            data={
                "action": "update",
                "label_id": str(new_label["id"]),
                "new_name": "改名标签",
                "new_color": "#654321",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("改名标签", self.client.get("/label/edit").get_data(as_text=True))

        # Unknown label is protected.
        response = self.client.post(
            "/label/edit",
            data={"action": "delete", "label_id": "0", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("无法删除", self.client.get("/label/edit").get_data(as_text=True))
        self.assertIn("未知标签", [label["name"] for label in self.env.read_json("labels.json")])

        response = self.client.post(
            "/label/edit", data={"action": "delete", "label_id": str(new_label["id"]), "csrf_token": token}
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("改名标签", [label["name"] for label in self.env.read_json("labels.json")])

    def test_subjects_ajax_management(self):
        from urllib.parse import urlencode

        token = self._token("/subjects")
        headers = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": token}
        body = urlencode(
            [
                ("action", "update_order"),
                ("subject_order", "3"),
                ("subject_name", "语文"),
                ("subject_order", "1"),
                ("subject_name", "数学"),
                ("subject_order", "2"),
                ("subject_name", "英语"),
                ("csrf_token", token),
            ]
        )
        response = self.client.post(
            "/subjects",
            data=body,
            content_type="application/x-www-form-urlencoded",
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        subjects = self.env.read_json("subjects.json")
        self.assertEqual(subjects[0]["name"], "数学")
        self.assertEqual(subjects[1]["name"], "英语")
        self.assertEqual(subjects[2]["name"], "语文")

        unique_word = "测试词条XYZ"
        response = self.client.post(
            "/subjects",
            data={"action": "add_word", "subject_id": "1", "new_word": unique_word},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        page = self.client.get("/subjects").get_data(as_text=True)
        self.assertIn(unique_word, page)

        response = self.client.post(
            "/subjects",
            data={"action": "remove_word", "subject_id": "1", "word": unique_word},
            headers=headers,
        )
        self.assertTrue(response.get_json()["success"])
        self.assertNotIn(unique_word, self.client.get("/subjects").get_data(as_text=True))

        response = self.client.post(
            "/subjects",
            data={"action": "add_word", "is_global": "true", "new_word": "全局新词"},
            headers=headers,
        )
        self.assertTrue(response.get_json()["success"])
        self.assertIn("全局新词", self.env.read_json("global_words.json"))

        # Non-AJAX submission still works and redirects.
        response = self.client.post(
            "/subjects",
            data={
                "action": "add_word",
                "is_global": "true",
                "new_word": "普通表单词",
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("全局新词", self.env.read_json("global_words.json"))
        self.assertIn("普通表单词", self.env.read_json("global_words.json"))

    def test_unknown_subjects_or_labels_messages(self):
        token = self._token()
        response = self.client.post(
            "/label/edit",
            data={"action": "delete", "label_id": "999", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        # Missing label ids are reported via flash.
        page = self.client.get("/label/edit").get_data(as_text=True)
        self.assertIn("无效", page)


class HomeworkRequireLoginTests(AppTestCase):
    homework_maintenance = False
    homework_require_login = True

    def test_homework_requires_login_and_assets_are_not_public(self):
        response = self.client.get("/homework")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/902504/auth?next=", response.headers["Location"])
        api = self.client.get("/api/homework")
        self.assertEqual(api.status_code, 401)
        self.assertTrue(api.is_json)
        asset = self.client.get("/static/js/homework.js", headers={"Accept": "*/*"})
        self.assertEqual(asset.status_code, 401)

    def test_logged_in_user_can_use_homework(self):
        from tests.support import login, LEGACY_PASSWORD

        login(self.client, "测试学生", "S001", LEGACY_PASSWORD)
        self.assertEqual(self.client.get("/homework").status_code, 200)
        self.assertEqual(self.client.get("/api/homework").status_code, 200)
        self.assertEqual(self.client.get("/static/js/homework.js").status_code, 200)

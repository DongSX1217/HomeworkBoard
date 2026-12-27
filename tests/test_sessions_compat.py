"""Compatibility with older Flask/Werkzeug (no partitioned cookies API)."""
from __future__ import annotations

import unittest
from unittest import mock

from flask.sessions import SessionInterface
from werkzeug.wrappers import Response

from homeworkboard.sessions import FileSessionInterface
from tests.support import AppEnv, LEGACY_PASSWORD, login, logout

_ORIGINAL_SET_COOKIE = Response.set_cookie
_ORIGINAL_DELETE_COOKIE = Response.delete_cookie


def _legacy_set_cookie(
    self,
    key,
    value="",
    max_age=None,
    expires=None,
    path="/",
    domain=None,
    secure=False,
    httponly=False,
    samesite=None,
):
    # Mirrors the Werkzeug 2.x signature (no ``partitioned`` keyword).
    return _ORIGINAL_SET_COOKIE(
        self,
        key,
        value,
        max_age=max_age,
        expires=expires,
        path=path,
        domain=domain,
        secure=secure,
        httponly=httponly,
        samesite=samesite,
    )


def _legacy_delete_cookie(
    self,
    key,
    path="/",
    domain=None,
    secure=False,
    httponly=False,
    samesite=None,
):
    # Older Werkzeug implemented delete via its own set_cookie call; emulate that
    # without going through the patched legacy set_cookie wrapper above.
    return _ORIGINAL_SET_COOKIE(
        self,
        key,
        "",
        max_age=0,
        expires=0,
        path=path,
        domain=domain,
        secure=secure,
        httponly=httponly,
        samesite=samesite,
    )


class SessionCompatibilityTests(unittest.TestCase):
    def test_kwarg_detection_handles_legacy_cookie_methods(self):
        def modern_set_cookie(self, key, value="", partitioned=False):
            return None

        self.assertFalse(FileSessionInterface._supports_kwarg(_legacy_set_cookie, "partitioned"))
        self.assertFalse(FileSessionInterface._supports_kwarg(_legacy_delete_cookie, "partitioned"))
        self.assertTrue(FileSessionInterface._supports_kwarg(modern_set_cookie, "partitioned"))

    def test_login_and_logout_without_partitioned_cookie_support(self):
        """Reproduces the server error: old Flask has no get_cookie_partitioned."""
        had_attr = "get_cookie_partitioned" in SessionInterface.__dict__
        original_attr = SessionInterface.__dict__.get("get_cookie_partitioned")
        if had_attr:
            delattr(SessionInterface, "get_cookie_partitioned")
        env = None
        try:
            with mock.patch.object(Response, "set_cookie", _legacy_set_cookie), mock.patch.object(
                Response, "delete_cookie", _legacy_delete_cookie
            ):
                env = AppEnv()
                client = env.app.test_client()
                response = client.get("/")
                self.assertEqual(response.status_code, 200)
                self.assertIsNotNone(client.get_cookie("hb_session"))

                response = login(client, "测试学生", "S001", LEGACY_PASSWORD)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(client.get("/902504").status_code, 200)

                response = logout(client)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(client.get("/902504").status_code, 302)

                # The session interface must not require the removed Flask 3.1 API.
                self.assertFalse(
                    env.app.session_interface._cookie_option(
                        env.app, "get_cookie_partitioned", False
                    )
                )
        finally:
            if env is not None:
                env.close()
            if had_attr:
                setattr(SessionInterface, "get_cookie_partitioned", original_attr)


if __name__ == "__main__":
    unittest.main()

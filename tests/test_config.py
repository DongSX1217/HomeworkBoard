"""Configuration precedence tests (environment overrides local config)."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.support import AppEnv


class ProxyConfigPrecedenceTests(unittest.TestCase):
    def _make_env(self, overrides):
        env = AppEnv(config_overrides=overrides)
        self.addCleanup(env.close)
        return env

    def test_environment_overrides_local_proxy_settings(self):
        with mock.patch.dict(
            os.environ,
            {"TRUSTED_PROXIES": "10.0.0.0/8", "ADMIN_IPS": "203.0.113.7"},
            clear=False,
        ):
            env = self._make_env({"TRUSTED_PROXIES": "127.0.0.1", "ADMIN_IPS": ""})
        self.assertEqual(env.app.config["TRUSTED_PROXIES"], "10.0.0.0/8")
        self.assertEqual(env.app.config["ADMIN_IPS"], "203.0.113.7")

    def test_empty_environment_value_can_disable_local_override(self):
        with mock.patch.dict(os.environ, {"TRUSTED_PROXIES": ""}, clear=False):
            env = self._make_env({"TRUSTED_PROXIES": "127.0.0.1"})
        self.assertEqual(env.app.config["TRUSTED_PROXIES"], "")


if __name__ == "__main__":
    unittest.main()

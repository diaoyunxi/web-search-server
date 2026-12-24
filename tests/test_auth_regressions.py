"""认证回归：非 ASCII 请求头不应打断连接。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss


class _Server:
    def __init__(self, api_key):
        self.api_key = api_key


class TestCheckAuth(unittest.TestCase):
    def _handler(self, key, api_key="secret"):
        handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)
        handler.server = _Server(api_key)
        handler.headers = {"X-Api-Key": key}
        return handler

    def test_correct_key(self):
        self.assertTrue(self._handler("secret")._check_auth())
        self.assertTrue(self._handler("", api_key="secret")._check_auth() is False)

    def test_non_ascii_key_returns_false(self):
        # 修复前 hmac.compare_digest 在这里抛 TypeError，do_POST/do_GET 直接断连
        for key in ("中文密钥", "é", "ключ", "😀"):
            with self.subTest(key=key):
                self.assertFalse(self._handler(key)._check_auth())

    def test_bearer_header_with_non_ascii(self):
        handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)
        handler.server = _Server("secret")
        handler.headers = {"Authorization": "Bearer 中文"}
        self.assertFalse(handler._check_auth())

    def test_no_key_configured_allows_all(self):
        self.assertTrue(self._handler("中文", api_key="")._check_auth())

    def _bearer_handler(self, authorization, api_key="secret"):
        handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)
        handler.server = _Server(api_key)
        handler.headers = {"Authorization": authorization}
        return handler

    def test_bearer_scheme_is_case_insensitive(self):
        for header in ("Bearer secret", "bearer secret", "BEARER secret"):
            with self.subTest(header=header):
                self.assertTrue(self._bearer_handler(header)._check_auth())

    def test_bearer_with_extra_spaces(self):
        self.assertTrue(self._bearer_handler("Bearer   secret")._check_auth())

    def test_credentials_are_not_stripped_of_repeated_scheme(self):
        self.assertFalse(self._bearer_handler("Bearer Bearer secret")._check_auth())

    def test_x_api_key_takes_precedence(self):
        handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)
        handler.server = _Server("secret")
        handler.headers = {"X-Api-Key": "secret", "Authorization": "Bearer wrong"}
        self.assertTrue(handler._check_auth())


if __name__ == "__main__":
    unittest.main(verbosity=2)

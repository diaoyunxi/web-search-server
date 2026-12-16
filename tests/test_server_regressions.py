"""审查回归用例：请求体健壮性、端口环境变量、搜索结果上限归一化。"""

import importlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss


class TestEnvPort(unittest.TestCase):
    def test_search_server_port_env_is_honoured(self):
        with mock.patch.dict(os.environ, {"SEARCH_SERVER_PORT": "12399"}):
            reloaded = importlib.reload(wss)
            self.addCleanup(importlib.reload, wss)
            self.assertEqual(reloaded.DEFAULT_PORT, 12399)

    def test_invalid_port_env_falls_back(self):
        with mock.patch.dict(os.environ, {"SEARCH_SERVER_PORT": "not-a-number"}):
            reloaded = importlib.reload(wss)
            self.addCleanup(importlib.reload, wss)
            self.assertEqual(reloaded.DEFAULT_PORT, 18923)


class TestRequestStructure(unittest.TestCase):
    def setUp(self):
        self.handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)

    def test_non_dict_messages_do_not_raise(self):
        resp = self.handler._handle_search_request(
            {
                "tools": [{"type": "web_search_20250305"}],
                "messages": ["oops", {"role": "user", "content": "hello"}],
            }
        )
        self.assertEqual(resp["role"], "assistant")

    def test_non_dict_tools_do_not_raise(self):
        resp = self.handler._handle_search_request(
            {
                "tools": ["oops"],
                "messages": [],
            }
        )
        self.assertIn("No web search tool", resp["content"][0]["text"])

    def test_non_list_messages_and_tools(self):
        resp = self.handler._handle_search_request(
            {
                "tools": "web_search_20250305",
                "messages": None,
            }
        )
        self.assertEqual(resp["type"], "message")

    def test_extract_query_skips_non_dict_messages(self):
        self.assertEqual(self.handler._extract_query(["x", None]), "")


class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return (
            b'<div class="result"><a class="result__a" href="https://a.com">A</a>'
            b'<a class="result__snippet">snip</a></div>'
            b'<div class="result"><a class="result__a" href="https://b.com">B</a>'
            b'<a class="result__snippet">snip2</a></div>'
        )


class TestMaxUses(unittest.TestCase):
    def setUp(self):
        self.handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)

    def test_string_max_results_does_not_raise(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse()):
            results = self.handler._perform_real_search("q", "5")
        self.assertEqual(len(results), 2)

    def test_none_and_negative_max_results(self):
        for value in (None, -1, 0, "oops"):
            with self.subTest(value=value):
                with mock.patch("urllib.request.urlopen", return_value=_FakeResponse()):
                    results = self.handler._perform_real_search("q", value)
                self.assertTrue(results)

    def test_handle_request_normalises_max_uses(self):
        seen = []
        self.handler._perform_real_search = lambda q, m: seen.append(m) or []
        self.handler._handle_search_request(
            {
                "tools": [{"type": "web_search_20250305", "max_uses": "3"}],
                "messages": [{"role": "user", "content": "q"}],
            }
        )
        self.assertEqual(seen, [3])


if __name__ == "__main__":
    unittest.main(verbosity=2)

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
            # 直接验证 CLI 省略 --port 时确实使用环境派生的默认值
            self.assertEqual(reloaded.build_parser().parse_args([]).port, 12399)

    def test_invalid_port_env_falls_back(self):
        for raw in ("not-a-number", "70000", "0", "-1"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"SEARCH_SERVER_PORT": raw}):
                    reloaded = importlib.reload(wss)
                    self.addCleanup(importlib.reload, wss)
                    self.assertEqual(reloaded.DEFAULT_PORT, 18923)
                    self.assertEqual(reloaded.build_parser().parse_args([]).port, 18923)


class TestRequestStructure(unittest.TestCase):
    def setUp(self):
        self.handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)

    def test_non_dict_messages_do_not_raise(self):
        # 打桩真实搜索，避免 DuckDuckGo 网络波动影响畸形消息处理用例
        with mock.patch.object(self.handler, "_perform_real_search", return_value=[]):
            resp = self.handler._handle_search_request(
                {
                    "tools": [{"type": "web_search_20250305"}],
                    "messages": ["oops", {"role": "user", "content": "hello"}],
                }
            )
        self.assertEqual(resp["role"], "assistant")

    def test_no_usable_user_message_does_not_search(self):
        with mock.patch.object(self.handler, "_perform_real_search") as search:
            resp = self.handler._handle_search_request(
                {"tools": [{"type": "web_search_20250305"}], "messages": ["oops"]}
            )
            search.assert_not_called()
        self.assertIn("No usable user message", resp["content"][0]["text"])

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


class TestInfiniteLimits(unittest.TestCase):
    def setUp(self):
        self.handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)

    def test_infinite_max_uses_does_not_close_request(self):
        seen = []
        self.handler._perform_real_search = lambda q, m: seen.append(m) or []
        self.handler._handle_search_request(
            {
                "tools": [{"type": "web_search_20250305", "max_uses": float("inf")}],
                "messages": [{"role": "user", "content": "q"}],
            }
        )
        self.assertEqual(seen, [5])

    def test_infinite_max_results_direct_call(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse()):
            results = self.handler._perform_real_search("q", float("inf"))
        self.assertTrue(results)


class TestLooseParsingFallback(unittest.TestCase):
    def setUp(self):
        self.handler = wss.SearchRequestHandler.__new__(wss.SearchRequestHandler)

    def test_fallback_returns_every_link(self):
        html = "".join(
            f'<a class="result__a" href="https://example.com/{i}">R{i}</a>'
            f'<a class="result__snippet">snip{i}</a>'
            for i in range(4)
        )

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return html.encode("utf-8")

        with mock.patch("urllib.request.urlopen", return_value=_Resp()):
            results = self.handler._perform_real_search("q", 5)
        self.assertEqual([r["url"] for r in results], [f"https://example.com/{i}" for i in range(4)])
        self.assertEqual([r["snippet"] for r in results], [f"snip{i}" for i in range(4)])

    def test_fallback_respects_max_results(self):
        html = "".join(f'<a class="result__a" href="https://example.com/{i}">R{i}</a>' for i in range(6))

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return html.encode("utf-8")

        with mock.patch("urllib.request.urlopen", return_value=_Resp()):
            results = self.handler._perform_real_search("q", 2)
        self.assertEqual(len(results), 2)


class TestShutdownClosesSocket(unittest.TestCase):
    def test_serve_forever_returning_normally_closes_server(self):
        fake_server = mock.MagicMock()
        with (
            mock.patch.object(wss, "HTTPServer", return_value=fake_server),
            mock.patch("signal.signal"),
            mock.patch.object(fake_server, "serve_forever", return_value=None),
        ):
            with mock.patch.object(sys, "argv", ["web_search_server.py"]):
                wss.main()
        fake_server.server_close.assert_called_once()

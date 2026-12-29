"""回归：搜索结果的 URL 必须是可用的绝对 http(s) 链接。

两个缺陷：

1. 相对路径 + 带 query 但没有 uddg 参数（如 /l/?q=1）会因为走
   `if parsed_qs:` 分支而永远到不了 `elif raw_href.startswith("/")` 的丢弃逻辑，
   被原样当作 url 返回。
2. 任意 scheme（如 javascript:alert(1)）完全没有校验，会原样进入响应的 url
   字段和 citations。客户端若渲染这个 URL 就成为 XSS 载体。

此外，绝对 URL 之外的形态（锚点、相对路径、data: 等）都应当被丢弃。
"""

import os
import sys
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestSearchResultUrlValidation(unittest.TestCase):
    def setUp(self):
        self.handler = SearchRequestHandler.__new__(SearchRequestHandler)
        self._original_urlopen = urllib.request.urlopen

    def tearDown(self):
        urllib.request.urlopen = self._original_urlopen

    def _search(self, href: str) -> list[dict]:
        html = f'<a class="result__a" href="{href}">Title</a>'.encode()
        urllib.request.urlopen = lambda req, timeout=None: _FakeResponse(html)
        return self.handler._perform_real_search("query", 5)

    def test_relative_url_with_query_is_dropped(self):
        """相对路径带 query 但无 uddg：必须丢弃，而不是原样返回。"""
        results = self._search("/l/?q=1")
        self.assertEqual(results, [], f"相对链接泄漏到结果里: {results}")

    def test_relative_url_without_query_is_dropped(self):
        results = self._search("/some/path")
        self.assertEqual(results, [], f"相对链接泄漏到结果里: {results}")

    def test_javascript_scheme_is_dropped(self):
        """javascript: 这类 scheme 必须丢弃，不能进入响应。"""
        results = self._search("javascript:alert(1)")
        self.assertEqual(results, [], f"javascript: 链接泄漏到结果里: {results}")

    def test_data_scheme_is_dropped(self):
        results = self._search("data:text/html;base64,PHNjcmlwdD4=")
        self.assertEqual(results, [], f"data: 链接泄漏到结果里: {results}")

    def test_anchor_only_link_is_dropped(self):
        results = self._search("#")
        self.assertEqual(results, [], f"锚点链接泄漏到结果里: {results}")

    def test_scheme_relative_link_is_dropped(self):
        """//evil.com/path 这种协议相对链接也必须丢弃。"""
        results = self._search("//evil.com/path")
        self.assertEqual(results, [], f"协议相对链接泄漏到结果里: {results}")

    def test_uddg_redirect_is_restored(self):
        """DDG 的 uddg 重定向链接必须正确还原成绝对 URL。"""
        results = self._search("/l/?uddg=https%3A%2F%2Freal.com%2Fpage&amp;rut=x")
        self.assertEqual(len(results), 1, results)
        self.assertEqual(results[0]["url"], "https://real.com/page")

    def test_absolute_http_url_is_kept(self):
        results = self._search("https://example.com/a")
        self.assertEqual(len(results), 1, results)
        self.assertEqual(results[0]["url"], "https://example.com/a")

    def test_absolute_http_url_with_uddg_like_query_is_kept(self):
        """绝对 URL 自身的 query 不能被误当成 DDG uddg 参数处理。"""
        results = self._search("https://example.com/a?q=1")
        self.assertEqual(len(results), 1, results)
        self.assertEqual(results[0]["url"], "https://example.com/a?q=1")

    def test_http_url_is_kept(self):
        results = self._search("http://example.com/a")
        self.assertEqual(len(results), 1, results)
        self.assertEqual(results[0]["url"], "http://example.com/a")


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""搜索结果解析：页面容器结构变化时也应返回多条结果并遵守上限。"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _FakeResponse:
    def __init__(self, html: bytes):
        self.html = html

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        return self.html if size == -1 else self.html[:size]


# 没有 class="result" 容器：旧实现会把整个 HTML 当成一块，只取第一条链接
_NO_CONTAINER_HTML = (
    b'<div class="wrap">'
    b'<a class="result__a" href="https://a.com">A</a><a class="result__snippet">snipA</a>'
    b'<a class="result__a" href="https://b.com">B</a><a class="result__snippet">snipB</a>'
    b'<a class="result__a" href="https://c.com">C</a><a class="result__snippet">snipC</a>'
    b"</div>"
)


class TestSearchResultParsing(unittest.TestCase):
    def setUp(self):
        self.handler = SearchRequestHandler.__new__(SearchRequestHandler)

    def test_multiple_results_without_result_container(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(_NO_CONTAINER_HTML)):
            results = self.handler._perform_real_search("q", 5)
        self.assertEqual(len(results), 3)
        self.assertEqual([r["url"] for r in results], ["https://a.com", "https://b.com", "https://c.com"])
        self.assertEqual([r["snippet"] for r in results], ["snipA", "snipB", "snipC"])

    def test_max_results_still_applies(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(_NO_CONTAINER_HTML)):
            results = self.handler._perform_real_search("q", 2)
        self.assertEqual(len(results), 2)

    def test_oversized_page_returns_none_instead_of_buffering(self):
        from web_search_server import MAX_SEARCH_HTML_SIZE

        huge = _NO_CONTAINER_HTML + b"x" * MAX_SEARCH_HTML_SIZE
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(huge)) as urlopen:
            results = self.handler._perform_real_search("q", 5)
        self.assertIsNone(results, "超限页面应按搜索失败处理，而不是整页读入解析")


if __name__ == "__main__":
    unittest.main(verbosity=2)

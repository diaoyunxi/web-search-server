"""回归：上游返回体被截断时不得抛出未捕获异常。

http.client.IncompleteRead 继承 HTTPException，不是 OSError 子类，
修复前会穿透 _perform_real_search 与 do_POST 的所有 except 分支。
"""

import http.client
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _TruncatedResponse:
    """模拟上游声明 Content-Length 后提前关闭连接。"""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, *args, **kwargs):
        raise http.client.IncompleteRead(b"<html>partial", 100)


class _BadStatusResponse:
    """模拟上游返回了非法状态行。"""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, *args, **kwargs):
        raise http.client.BadStatusLine("not a status line")


class TestUpstreamHTTPException(unittest.TestCase):
    def setUp(self):
        self.handler = SearchRequestHandler.__new__(SearchRequestHandler)

    def test_incomplete_read_returns_none(self):
        with mock.patch("urllib.request.urlopen", return_value=_TruncatedResponse()):
            results = self.handler._perform_real_search("q", 5)
        self.assertIsNone(results)

    def test_bad_status_line_returns_none(self):
        with mock.patch("urllib.request.urlopen", return_value=_BadStatusResponse()):
            results = self.handler._perform_real_search("q", 5)
        self.assertIsNone(results)

    def test_failed_search_reports_failure_not_empty_results(self):
        with mock.patch("urllib.request.urlopen", return_value=_TruncatedResponse()):
            results = self.handler._perform_real_search("q", 5)
        response = self.handler._build_search_response(results, "q", search_failed=results is None)
        self.assertIn("failed", response["content"][0]["text"])
        self.assertEqual(response["content"][1]["type"], "web_search_tool_result")


if __name__ == "__main__":
    unittest.main(verbosity=2)

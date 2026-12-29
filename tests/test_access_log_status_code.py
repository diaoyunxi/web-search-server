"""回归：访问日志必须包含状态码，且不能因缺少格式化参数而崩溃。

标准库 BaseHTTPRequestHandler.log_message 的语义是 `format % args`：

- log_request 调用 log_message('"%s" %s %s', requestline, code, size)
- log_error    调用 log_message(format, *args)

仓库里的覆盖实现只打印 args[0]，把 format 和其余参数全部丢掉：

- 状态码（200 / 401 / 404 ...）永远不出现在日志里，
- log_error 的错误描述丢失，
- 无参数调用 log_message("msg") 会抛 IndexError。
"""

import http.server
import io
import os
import socket
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _Server(http.server.HTTPServer):
    daemon_threads = True


class TestAccessLogIncludesStatusCode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = _Server(("127.0.0.1", 0), SearchRequestHandler)
        cls.server.api_key = "secret123"
        cls.server.cors_origin = "*"
        cls.server.request_log = []
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _request(self, payload: bytes) -> bytes:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(payload)
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
            return b"".join(chunks)
        finally:
            s.close()

    def _capture_log(self, payload: bytes) -> str:
        buf = io.StringIO()
        with redirect_stderr(buf):
            self._request(payload)
            time.sleep(0.15)
        return buf.getvalue()

    def test_successful_request_log_contains_status_code(self):
        log = self._capture_log(b"GET /health HTTP/1.0\r\n\r\n")
        self.assertIn("200", log, f"日志缺少状态码: {log!r}")

    def test_unauthorized_request_log_contains_status_code(self):
        log = self._capture_log(b"GET /log HTTP/1.0\r\n\r\n")
        self.assertIn("401", log, f"日志缺少状态码: {log!r}")

    def test_not_found_log_contains_status_code(self):
        log = self._capture_log(b"GET /nope HTTP/1.0\r\n\r\n")
        self.assertIn("404", log, f"日志缺少状态码: {log!r}")

    def test_log_lines_are_distinguishable_by_status(self):
        """不同状态码的请求必须在日志里可区分。"""
        ok_log = self._capture_log(b"GET /health HTTP/1.0\r\n\r\n")
        not_found_log = self._capture_log(b"GET /nope HTTP/1.0\r\n\r\n")
        self.assertNotEqual(ok_log.strip(), not_found_log.strip(), "不同状态的请求产生了完全相同的日志")

    def test_log_message_without_args_does_not_raise(self):
        """无格式化参数的调用不得抛 IndexError。"""
        handler = SearchRequestHandler.__new__(SearchRequestHandler)
        buf = io.StringIO()
        with redirect_stderr(buf):
            handler.log_message("plain message")
        self.assertIn("plain message", buf.getvalue())

    def test_log_message_formats_all_arguments(self):
        """format 与全部 args 必须参与格式化。"""
        handler = SearchRequestHandler.__new__(SearchRequestHandler)
        buf = io.StringIO()
        with redirect_stderr(buf):
            handler.log_message("code %d, message %s", 404, "Not Found")
        out = buf.getvalue()
        self.assertIn("404", out)
        self.assertIn("Not Found", out)

    def test_request_line_is_logged(self):
        """请求行必须出现在日志中。"""
        log = self._capture_log(b"GET /health HTTP/1.0\r\n\r\n")
        self.assertIn("/health", log, f"日志缺少请求行: {log!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)

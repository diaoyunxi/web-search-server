"""回归：深层嵌套 JSON 不得让连接被重置。

json.loads 对极深嵌套会抛 RecursionError，它不是 JSONDecodeError 的子类，
修复前会穿透 do_POST 的所有 except 分支，客户端只拿到被重置的连接。
"""

import http.server
import json
import os
import socket
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _Server(http.server.HTTPServer):
    daemon_threads = True


class TestDeepJson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = _Server(("127.0.0.1", 0), SearchRequestHandler)
        cls.server.api_key = ""
        cls.server.cors_origin = "*"
        cls.server.request_log = []
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post_raw(self, body: bytes, timeout=10):
        """发送原始请求体并返回 (状态码, 响应体)。"""
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
            s.settimeout(timeout)
            head = (
                f"POST /messages HTTP/1.1\r\n"
                f"Host: 127.0.0.1\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode()
            s.sendall(head + body)
            chunks = []
            while True:
                try:
                    data = s.recv(65536)
                except socket.timeout:
                    break
                if not data:
                    break
                chunks.append(data)
        raw = b"".join(chunks)
        if not raw:
            raise AssertionError("连接被服务端重置，没有收到任何响应")
        status_line = raw.split(b"\r\n", 1)[0]
        status = int(status_line.split(b" ")[1])
        return status, raw

    def test_recursion_error_is_not_json_decode_error(self):
        """确认 RecursionError 确实不会被现有的 except json.JSONDecodeError 捕获。"""
        deep = b"[" * 100000 + b"]" * 100000
        with self.assertRaises(RecursionError):
            json.loads(deep)
        self.assertFalse(issubclass(RecursionError, json.JSONDecodeError))

    def test_deep_json_returns_400_not_connection_reset(self):
        """深嵌套 JSON 必须得到 400 响应，而不是被重置的连接。"""
        deep = b"[" * 100000 + b"]" * 100000
        status, raw = self._post_raw(deep)
        self.assertEqual(status, 400)
        self.assertIn(b"Invalid JSON", raw)

    def test_service_survives_deep_json(self):
        """发完深嵌套 JSON 后服务必须仍能正常响应其它请求。"""
        deep = b"[" * 100000 + b"]" * 100000
        self._post_raw(deep)
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.settimeout(5)
            s.sendall(b"GET /health HTTP/1.0\r\n\r\n")
            raw = b""
            while True:
                data = s.recv(65536)
                if not data:
                    break
                raw += data
        self.assertIn(b"200", raw.split(b"\r\n")[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""回归：端点路由必须忽略 query string。

`BaseHTTPRequestHandler.path` 是**原始请求目标**，包含 query string：

    GET /health?probe=1 HTTP/1.1  ->  self.path == "/health?probe=1"

代码里用 `self.path == "/health"` 精确匹配，于是任何带 query 的请求都落到
404 分支。监控探针、缓存穿透参数、客户端 SDK 默认追加的参数都会让健康检查
莫名失败。
"""

import http.server
import os
import socket
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _Server(http.server.HTTPServer):
    daemon_threads = True


class TestQueryStringRouting(unittest.TestCase):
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

    def _get(self, target: bytes) -> bytes:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(b"GET " + target + b" HTTP/1.0\r\n\r\n")
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
            return b"".join(chunks)
        finally:
            s.close()

    def _status(self, target: bytes) -> bytes:
        response = self._get(target)
        return response.split(b"\r\n")[0] if response else b"<no response>"

    def test_health_with_query_is_200(self):
        """带 query 的健康检查必须返回 200，而不是 404。"""
        self.assertIn(b"200", self._status(b"/health?probe=1"))

    def test_health_with_empty_query_is_200(self):
        self.assertIn(b"200", self._status(b"/health?"))

    def test_root_with_query_is_200(self):
        self.assertIn(b"200", self._status(b"/?x=1"))

    def test_stats_with_query_is_200(self):
        """带 query 的 /stats 必须能正常返回（需带认证）。"""
        response = self._get(b"/stats?x=1")
        self.assertIn(b"401", response.split(b"\r\n")[0], response[:120])

    def test_log_with_query_reaches_authentication(self):
        """带 query 的 /log 必须走到认证逻辑（无 key 时 401），而不是 404。"""
        response = self._get(b"/log?x=1")
        self.assertIn(b"401", response.split(b"\r\n")[0], response[:120])

    def test_unknown_path_with_query_is_still_404(self):
        """未知路径带 query 仍然必须是 404。"""
        self.assertIn(b"404", self._status(b"/nope?x=1"))

    def test_plain_health_still_200(self):
        self.assertIn(b"200", self._status(b"/health"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

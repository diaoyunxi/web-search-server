"""回归：非法编码的请求体必须返回 400，而不是让连接被重置。

json.loads(bytes) 内部会做编码探测：当字节不是合法 UTF-8、又没有 BOM 时，
会抛 UnicodeDecodeError。UnicodeDecodeError 是 ValueError 的子类，但
do_POST 只捕获 json.JSONDecodeError，因此异常会穿透到 socketserver，
客户端拿不到任何 HTTP 响应，连接被直接重置。
"""

import http.server
import os
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class _Server(http.server.HTTPServer):
    daemon_threads = True


class TestInvalidEncodingBody(unittest.TestCase):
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

    def _post_raw(self, payload: bytes, timeout: float = 5.0) -> bytes:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=timeout)
        try:
            s.sendall(
                b"POST /messages HTTP/1.0\r\nContent-Type: application/json\r\n"
                b"Content-Length: %d\r\n\r\n" % len(payload)
            )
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

    def test_invalid_utf8_body_returns_400(self):
        """非 UTF-8 且无 BOM 的字节必须得到 400，而不是连接被重置。"""
        response = self._post_raw(b'\x80{"a": 1}')
        self.assertTrue(response, "连接被重置，客户端没有收到任何响应")
        self.assertIn(b"400", response.split(b"\r\n")[0], response[:120])

    def test_truncated_multibyte_sequence_returns_400(self):
        """被截断的多字节序列同样必须得到 400。"""
        response = self._post_raw(b'{"a": "\xe4\xb8')
        self.assertTrue(response, "连接被重置，客户端没有收到任何响应")
        self.assertIn(b"400", response.split(b"\r\n")[0], response[:120])

    def test_valid_body_still_works(self):
        """正常请求不得被这次修复影响。"""
        response = self._post_raw(b'{"messages": []}')
        self.assertTrue(response)
        self.assertIn(b"200", response.split(b"\r\n")[0], response[:120])

    def test_invalid_json_still_returns_400(self):
        """非法 JSON 仍然返回 400。"""
        response = self._post_raw(b"not json at all")
        self.assertTrue(response)
        self.assertIn(b"400", response.split(b"\r\n")[0], response[:120])

    def test_server_survives_invalid_encoding_body(self):
        """一次非法编码请求后，服务必须继续正常响应。"""
        self._post_raw(b'\x80{"a": 1}')
        time.sleep(0.1)
        response = self._post_raw(b'{"messages": []}')
        self.assertTrue(response)
        self.assertIn(b"200", response.split(b"\r\n")[0], response[:120])


if __name__ == "__main__":
    unittest.main(verbosity=2)

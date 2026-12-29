"""回归：空闲/半开连接不得冻结整个服务。

HTTPServer 是单线程的，而 BaseHTTPRequestHandler 在读取请求行与请求头时
默认没有超时。一个建立后不发送任何字节的 TCP 连接，会让服务端永久阻塞在
rfile.readline() 上，后续所有请求（含 /health）都得不到响应。

修复方式：setup() 里给 socket 设置 CONNECTION_TIMEOUT。
"""

import http.server
import os
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss
from web_search_server import CONNECTION_TIMEOUT, SearchRequestHandler


class _Server(http.server.HTTPServer):
    daemon_threads = True


class TestConnectionTimeout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 把连接超时压到 1 秒，让测试可以在秒级内观察到超时生效
        cls._orig_timeout = wss.CONNECTION_TIMEOUT
        wss.CONNECTION_TIMEOUT = 1
        cls.server = _Server(("127.0.0.1", 0), SearchRequestHandler)
        cls.server.api_key = ""
        cls.server.cors_origin = "*"
        cls.server.request_log = []
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        wss.CONNECTION_TIMEOUT = cls._orig_timeout
        cls.server.shutdown()
        cls.server.server_close()

    def _health(self, timeout=5):
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(b"GET /health HTTP/1.0\r\n\r\n")
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        return b"".join(chunks)

    def test_socket_has_timeout_set(self):
        """Handler 建立连接后 socket 上必须带超时。"""
        seen = []
        original_setup = SearchRequestHandler.setup

        def spy(self):
            original_setup(self)
            seen.append(self.connection.gettimeout())

        SearchRequestHandler.setup = spy
        try:
            self._health()
        finally:
            SearchRequestHandler.setup = original_setup
        self.assertTrue(seen, "setup 未被调用")
        self.assertEqual(seen[0], 1)

    def test_idle_connection_does_not_freeze_service(self):
        """一个不发任何字节的连接建立后，服务必须仍能响应后续请求。

        修复前：服务端永久阻塞在读请求行上，后续请求全部超时。
        修复后：socket 超时到期后该连接被放弃，服务恢复处理后续请求。
        """
        idle = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            time.sleep(0.2)  # 连接已建立但不发送任何字节
            # 服务被这个空闲连接占住；等超时到期后应恢复
            deadline = time.time() + 10
            body = b""
            while time.time() < deadline:
                try:
                    body = self._health(timeout=2)
                    break
                except (socket.timeout, OSError):
                    time.sleep(0.3)
            self.assertIn(b"200", body.split(b"\r\n")[0], "空闲连接冻结了整个服务")
        finally:
            idle.close()

    def test_service_recovers_after_client_disconnects(self):
        """客户端断开后服务必须能立刻恢复正常响应。"""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(b"GET /health HTTP/1.0\r\n")  # 半开：不发结束空行
        time.sleep(0.2)
        s.close()
        time.sleep(0.3)
        body = self._health(timeout=5)
        self.assertIn(b"200", body.split(b"\r\n")[0])
        self.assertIn(b"web-search-server", body)


class TestDefaultTimeoutValue(unittest.TestCase):
    def test_default_connection_timeout_is_sane(self):
        """默认连接超时必须为正且不超过 120 秒。"""
        self.assertGreater(CONNECTION_TIMEOUT, 0)
        self.assertLessEqual(CONNECTION_TIMEOUT, 120)


if __name__ == "__main__":
    unittest.main(verbosity=2)

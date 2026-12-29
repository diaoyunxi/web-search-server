"""回归：请求日志里的请求体必须脱敏敏感字段。

头部已经做了脱敏（authorization / x-api-key / cookie / x-auth-token -> "***"），
但**请求体**是原样存进日志并由 GET /log 原样返回的。用户提交的
api_key、password、token 等敏感字段会完整出现在 /log 的响应里 (CWE-532)。

日志端点只用于排查问题，排查并不需要看到凭据的明文。
"""

import http.server
import json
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


class TestRequestBodyRedaction(unittest.TestCase):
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

    def setUp(self):
        self.server.request_log.clear()

    def _post(self, payload: dict) -> None:
        body = json.dumps(payload).encode()
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(b"POST /messages HTTP/1.0\r\nContent-Length: %d\r\n\r\n" % len(body))
            s.sendall(body)
            while True:
                data = s.recv(4096)
                if not data:
                    break
        finally:
            s.close()
        time.sleep(0.1)

    def _logged_body(self) -> str:
        self.assertEqual(len(self.server.request_log), 1, self.server.request_log)
        return json.dumps(self.server.request_log[0]["body"], ensure_ascii=False)

    def test_top_level_api_key_is_redacted(self):
        self._post({"api_key": "sk-real-secret-abc123", "messages": []})
        logged = self._logged_body()
        self.assertNotIn("sk-real-secret-abc123", logged, f"api_key 未脱敏: {logged}")
        self.assertIn("***", logged)

    def test_password_is_redacted(self):
        self._post({"password": "hunter2", "messages": []})
        logged = self._logged_body()
        self.assertNotIn("hunter2", logged, f"password 未脱敏: {logged}")

    def test_authorization_field_is_redacted(self):
        self._post({"authorization": "Bearer tok-xyz", "messages": []})
        logged = self._logged_body()
        self.assertNotIn("tok-xyz", logged, f"authorization 未脱敏: {logged}")

    def test_token_field_is_redacted(self):
        expected = "abc.def.ghi"
        self._post({"access_token": expected, "messages": []})
        logged = self._logged_body()
        self.assertNotIn(expected, logged, f"token 未脱敏: {logged}")

    def test_secret_field_is_redacted(self):
        expected = "s3cr3t"
        self._post({"client_secret": expected, "messages": []})
        logged = self._logged_body()
        self.assertNotIn(expected, logged, f"secret 未脱敏: {logged}")

    def test_nested_sensitive_field_is_redacted(self):
        """嵌套在 dict 里的敏感字段同样要脱敏。"""
        self._post({"config": {"api_key": "sk-nested-secret", "name": "app"}})
        logged = self._logged_body()
        self.assertNotIn("sk-nested-secret", logged, f"嵌套 api_key 未脱敏: {logged}")
        self.assertIn("app", logged, "非敏感字段不应被删掉")

    def test_sensitive_field_in_list_is_redacted(self):
        """嵌套在 list 里的敏感字段同样要脱敏。"""
        self._post({"items": [{"password": "list-secret"}, {"id": 1}]})
        logged = self._logged_body()
        self.assertNotIn("list-secret", logged, f"list 内 password 未脱敏: {logged}")
        self.assertIn("1", logged)

    def test_non_sensitive_fields_are_preserved(self):
        """排查日志需要看到非敏感内容，脱敏不能把它们一起抹掉。"""
        self._post({"messages": [{"role": "user", "content": "hello world"}]})
        logged = self._logged_body()
        self.assertIn("hello world", logged)
        self.assertIn("user", logged)

    def test_redaction_does_not_change_response_body(self):
        """脱敏只作用于日志，不能影响实际处理与响应。"""
        expected = "sk-response-secret"
        body = json.dumps({"api_key": expected, "messages": []}).encode()
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(b"POST /messages HTTP/1.0\r\nContent-Length: %d\r\n\r\n" % len(body))
            s.sendall(body)
            data = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            s.close()
        self.assertIn(b"200", data.split(b"\r\n")[0], data[:120])


if __name__ == "__main__":
    unittest.main(verbosity=2)

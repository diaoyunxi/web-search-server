"""CORS 回归：通配 CORS 不应把请求日志暴露给任意来源。"""

import os
import sys
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss


class TestCorsOnSensitiveEndpoints(unittest.TestCase):
    def setUp(self):
        self.server = wss.HTTPServer(("127.0.0.1", 0), wss.SearchRequestHandler)
        self.server.request_log = []
        self.server.api_key = ""
        self.server.cors_origin = "*"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _get(self, path):
        url = "http://127.0.0.1:%d%s" % (self.server.server_address[1], path)
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, dict(response.headers)

    def test_health_still_allows_wildcard(self):
        status, headers = self._get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_log_does_not_expose_wildcard(self):
        status, headers = self._get("/log")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_stats_does_not_expose_wildcard(self):
        status, headers = self._get("/stats")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_explicit_origin_is_still_sent_for_log(self):
        self.server.cors_origin = "https://example.com"
        status, headers = self._get("/log")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "https://example.com")


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""回归：限流表不得随不同 IP 无界增长，且 GET 端点也受限流保护。

原实现的 _request_counts 只清理时间戳、不删除 key，攻击者用大量不同来源 IP
就能让字典无限增长；同时 /log 与 /stats 不走限流，可被高频拉取。
"""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss
from web_search_server import SearchRequestHandler


class TestRateLimitTableGrowth(unittest.TestCase):
    def setUp(self):
        wss._request_counts.clear()

    def tearDown(self):
        wss._request_counts.clear()

    def test_expired_ips_are_removed(self):
        """超过 60 秒未活跃的 IP 必须从表中删除。"""
        wss._check_rate_limit("1.2.3.4")
        self.assertIn("1.2.3.4", wss._request_counts)

        base = time.time()
        with mock.patch.object(wss._time, "time", return_value=base + 61):
            wss._check_rate_limit("5.6.7.8")
        self.assertNotIn("1.2.3.4", wss._request_counts)

    def test_table_size_is_bounded(self):
        """跟踪的不同 IP 数量必须有上限。"""
        with mock.patch.object(wss, "MAX_TRACKED_IPS", 100):
            for i in range(1000):
                wss._check_rate_limit(f"10.0.{(i // 256) % 256}.{i % 256}")
            self.assertLessEqual(len(wss._request_counts), 100)

    def test_recent_ips_are_not_evicted(self):
        """淘汰时必须保留最近活跃的 IP，不能把正在使用的客户端踢掉。"""
        with mock.patch.object(wss, "MAX_TRACKED_IPS", 10):
            for i in range(10):
                wss._check_rate_limit(f"10.0.0.{i}")
            time.sleep(0.01)
            for i in range(10):
                wss._check_rate_limit(f"10.0.1.{i}")
            # 最新的 10 个必须还在
            for i in range(10):
                self.assertIn(f"10.0.1.{i}", wss._request_counts)

    def test_rate_limit_still_works(self):
        """限流行为本身不能被改坏。"""
        limit = wss.MAX_REQUESTS_PER_MINUTE
        allowed = sum(1 for _ in range(limit + 10) if wss._check_rate_limit("9.9.9.9"))
        self.assertEqual(allowed, limit)


class TestGetEndpointsRateLimited(unittest.TestCase):
    """GET /log 与 /stats 必须走限流；/health 不消耗配额。"""

    def _make_handler(self, path="/log"):
        handler = SearchRequestHandler.__new__(SearchRequestHandler)
        handler.client_address = ("127.0.0.1", 12345)
        handler.headers = {}
        handler.path = path
        # request_log 是只读 property，数据挂在 server 上
        handler.server = type("Srv", (), {"api_key": "", "cors_origin": "*", "request_log": []})()
        return handler

    def test_log_and_stats_are_rate_limited(self):
        for path in ("/log", "/stats"):
            handler = self._make_handler(path)
            sent = []
            handler._send_json_response = lambda code, data, _sent=sent: _sent.append(code)

            with mock.patch.object(wss, "_check_rate_limit", return_value=False):
                handler.do_GET()
            self.assertEqual(sent, [429], f"{path} 未走限流")

    def test_health_is_not_rate_limited(self):
        handler = self._make_handler("/health")
        sent = []
        handler._send_json_response = lambda code, data: sent.append(code)

        with mock.patch.object(wss, "_check_rate_limit", return_value=False):
            handler.do_GET()
        self.assertNotIn(429, sent)


if __name__ == "__main__":
    unittest.main(verbosity=2)

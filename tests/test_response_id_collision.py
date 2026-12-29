"""回归：响应 message id 在同一秒内必须唯一。

响应 id 用 f"msg_{int(time.time())}" 生成，只精确到秒。同一秒内处理多个请求时
（例如并发、批量重试、上游很快返回），两个不同请求会拿到完全相同的 id，
客户端无法把响应与请求对应起来。
"""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class TestResponseIdUniqueness(unittest.TestCase):
    def setUp(self):
        self.handler = SearchRequestHandler.__new__(SearchRequestHandler)

    def test_ids_are_unique_within_same_second(self):
        """同一秒内连续生成的 id 必须互不相同。"""
        ids = [self.handler._next_response_id() for _ in range(200)]
        self.assertEqual(len(ids), len(set(ids)), "同一秒内出现了重复的响应 id")

    def test_ids_remain_unique_across_threads(self):
        """并发场景下也必须唯一。"""
        collected = []
        lock = threading.Lock()

        def worker():
            local = [self.handler._next_response_id() for _ in range(50)]
            with lock:
                collected.extend(local)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(collected), len(set(collected)), "并发下出现了重复的响应 id")

    def test_id_format_keeps_timestamp_prefix(self):
        """id 仍应以 msg_ 开头并带时间戳，便于人工排查。"""
        response_id = self.handler._next_response_id()
        self.assertTrue(response_id.startswith("msg_"), response_id)
        self.assertGreaterEqual(len(response_id.split("_")), 2, response_id)

    def test_search_responses_use_unique_ids(self):
        """两条搜索响应即使在同一秒生成，id 也必须不同。"""
        handler = SearchRequestHandler.__new__(SearchRequestHandler)
        handler._perform_real_search = lambda q, m: []

        no_tool = handler._handle_search_request({"tools": [], "messages": [{"role": "user", "content": "hi"}]})
        with_tool = handler._handle_search_request(
            {
                "tools": [{"type": "web_search_20250305"}],
                "messages": [{"role": "user", "content": "hi"}],
            }
        )
        self.assertNotEqual(no_tool["id"], with_tool["id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

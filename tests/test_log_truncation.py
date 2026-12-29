"""回归：请求日志不得把整个请求体原样留存。

日志保留条数上限 _max_log_size=1000，请求体上限 MAX_BODY_SIZE=1 MiB。
两者相乘 => 日志最坏占用约 1 GiB 内存，「防止长期运行内存无限增长」的意图落空。
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import LOG_BODY_MAX_CHARS, SearchRequestHandler


class TestLogTruncation(unittest.TestCase):
    def test_large_string_is_truncated(self):
        payload = {"messages": [{"role": "user", "content": "x" * (1024 * 1024)}]}
        out = SearchRequestHandler._truncate_for_log(payload)
        size = len(json.dumps(out, ensure_ascii=False))
        self.assertLess(size, LOG_BODY_MAX_CHARS * 2, f"截断后仍有 {size} 字符")

    def test_many_small_fields_are_truncated(self):
        """逐字段都短，但字段数量极多 —— 整体也必须被截断。"""
        payload = {"messages": [{"role": "user", "content": "y" * 10} for _ in range(5000)]}
        size_before = len(json.dumps(payload, ensure_ascii=False))
        out = SearchRequestHandler._truncate_for_log(payload)
        size_after = len(json.dumps(out, ensure_ascii=False))
        self.assertGreater(size_before, LOG_BODY_MAX_CHARS * 2)
        self.assertLess(size_after, LOG_BODY_MAX_CHARS * 2, f"截断后仍有 {size_after} 字符")

    def test_small_payload_untouched(self):
        payload = {"messages": [{"role": "user", "content": "hello"}]}
        self.assertEqual(SearchRequestHandler._truncate_for_log(payload), payload)

    def test_truncation_is_marked(self):
        payload = {"messages": [{"role": "user", "content": "x" * 100000}]}
        out = SearchRequestHandler._truncate_for_log(payload)
        self.assertIn("truncated", json.dumps(out, ensure_ascii=False))

    def test_original_payload_not_mutated(self):
        payload = {"messages": [{"role": "user", "content": "x" * 100000}]}
        SearchRequestHandler._truncate_for_log(payload)
        self.assertEqual(len(payload["messages"][0]["content"]), 100000)

    def test_non_serialisable_falls_back_to_repr(self):
        out = SearchRequestHandler._truncate_for_log({"x": object()})
        self.assertIsInstance(out, str)


if __name__ == "__main__":
    unittest.main(verbosity=2)

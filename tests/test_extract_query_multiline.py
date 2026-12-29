"""回归：提取搜索查询时必须保留换行。

`re.search(r"Perform a web search for the query: (.+)", content)` 里的 `.`
默认**不匹配换行符**（没有 re.DOTALL），所以多行查询会被截断成第一行：

    "Perform a web search for the query: line1\\nline2"  ->  "line1"

Anthropic 发出的搜索请求里用户输入经常含换行，这样送去搜索引擎的查询词
就是残缺的，搜索结果会明显偏离用户意图。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web_search_server import SearchRequestHandler


class TestExtractQueryMultiline(unittest.TestCase):
    def setUp(self):
        self.handler = SearchRequestHandler.__new__(SearchRequestHandler)

    def test_multiline_string_content_keeps_newlines(self):
        content = "Perform a web search for the query: line1\nline2"
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, "line1\nline2", f"多行查询被截断: {query!r}")

    def test_multiline_content_block_keeps_newlines(self):
        content = [{"type": "text", "text": "Perform a web search for the query: 第一行\n第二行"}]
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, "第一行\n第二行", f"多行查询被截断: {query!r}")

    def test_three_lines_are_all_kept(self):
        content = "Perform a web search for the query: a\nb\nc"
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, "a\nb\nc", f"多行查询被截断: {query!r}")

    def test_plain_multiline_content_without_prefix_is_kept(self):
        """没有前缀时整段内容都应保留。"""
        content = "first line\nsecond line"
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, content, f"多行内容被截断: {query!r}")

    def test_single_line_prefix_still_works(self):
        """单行行为不变。"""
        content = "Perform a web search for the query: cat"
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, "cat")

    def test_trailing_whitespace_is_preserved_as_before(self):
        """尾随空白的既有行为保持不变（本次修复不顺带改这个）。"""
        content = "Perform a web search for the query: cat   "
        query = self.handler._extract_query([{"role": "user", "content": content}])
        self.assertEqual(query, "cat   ")


if __name__ == "__main__":
    unittest.main(verbosity=2)

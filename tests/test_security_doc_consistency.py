"""回归：SECURITY.md 里写的环境变量名必须与代码实际读取的一致。

SECURITY.md 的「Security Best Practices for Deployment」写的是
``HOST=127.0.0.1`` 和 ``API_KEY=...``，但代码实际读取的是
``SEARCH_SERVER_HOST`` / ``DEEPSEEK_API_KEY``。照文档设置环境变量不会被读取，
最危险的后果是 API 密钥静默失效：服务以为没配置密钥，于是放行所有请求
（``_check_auth`` 在未设置 required_key 时直接 return True）。
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestSecurityDocEnvVarNames(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(REPO_ROOT, "SECURITY.md"), encoding="utf-8") as f:
            self.security_md = f.read()
        with open(os.path.join(REPO_ROOT, "web_search_server.py"), encoding="utf-8") as f:
            self.source = f.read()

    def _code_env_vars(self) -> set[str]:
        found = set(re.findall(r'os\.getenv\("([^"]+)"', self.source))
        found |= set(re.findall(r'os\.environ\.get\("([^"]+)"', self.source))
        found |= set(re.findall(r'_env_int\("([^"]+)"', self.source))
        return found

    def test_code_reads_expected_env_vars(self):
        """先确认代码确实读这四个变量（防止测试自身写错）。"""
        env_vars = self._code_env_vars()
        for name in (
            "SEARCH_SERVER_HOST",
            "SEARCH_SERVER_PORT",
            "DEEPSEEK_API_KEY",
            "SEARCH_SERVER_CORS_ORIGIN",
        ):
            self.assertIn(name, env_vars, f"代码不再读取 {name}")

    def test_doc_does_not_recommend_unknown_host_env_var(self):
        """SECURITY.md 不得再推荐代码根本不读取的 HOST。"""
        self.assertNotIn(
            "`HOST=",
            self.security_md,
            "SECURITY.md 仍推荐设置 HOST，但代码只读取 SEARCH_SERVER_HOST",
        )

    def test_doc_does_not_recommend_unknown_api_key_env_var(self):
        """SECURITY.md 不得再推荐代码根本不读取的 API_KEY。"""
        self.assertNotIn(
            "`API_KEY=",
            self.security_md,
            "SECURITY.md 仍推荐设置 API_KEY，但代码只读取 DEEPSEEK_API_KEY",
        )

    def test_doc_mentions_real_host_env_var(self):
        self.assertIn("SEARCH_SERVER_HOST", self.security_md)

    def test_doc_mentions_real_api_key_env_var(self):
        self.assertIn("DEEPSEEK_API_KEY", self.security_md)

    def test_doc_env_vars_are_all_read_by_code(self):
        """文档里提到的每个 SEARCH_SERVER_*/DEEPSEEK_* 变量都必须被代码读取。"""
        code_env_vars = self._code_env_vars()
        mentioned = set(re.findall(r"`((?:SEARCH_SERVER|DEEPSEEK)_[A-Z_]+)=", self.security_md))
        self.assertTrue(mentioned, "SECURITY.md 里没有提到任何实际的环境变量")
        for name in mentioned:
            self.assertIn(name, code_env_vars, f"SECURITY.md 提到了代码不读取的 {name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)

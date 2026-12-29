"""回归：--port 越界时必须给出清晰的错误，而不是未捕获的 OverflowError 堆栈。

环境变量 SEARCH_SERVER_PORT 走 _env_int()，越界会回退到默认值；但命令行
--port 走 argparse 的 type=int，没有任何范围校验，直接把 70000 / -1 传给
HTTPServer，绑定时抛 OverflowError 堆栈。
"""

import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web_search_server as wss


class TestCliPortValidation(unittest.TestCase):
    def _parse(self, argv: list[str]):
        """用给定 argv 解析参数，SystemExit 视为校验失败。"""
        parser = wss.build_parser()
        old = sys.argv
        sys.argv = ["web_search_server.py", *argv]
        try:
            return parser.parse_args()
        finally:
            sys.argv = old

    def test_valid_port_is_accepted(self):
        args = self._parse(["--port", "8080"])
        self.assertEqual(args.port, 8080)

    def test_port_above_range_is_rejected(self):
        """大于 65535 的端口必须被拒绝。"""
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                self._parse(["--port", "70000"])

    def test_negative_port_is_rejected(self):
        """负数端口必须被拒绝。"""
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                self._parse(["--port", "-1"])

    def test_zero_port_is_rejected(self):
        """0 端口没有实际意义（会被当作随机端口），必须被拒绝。"""
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                self._parse(["--port", "0"])

    def test_max_valid_port_is_accepted(self):
        args = self._parse(["--port", "65535"])
        self.assertEqual(args.port, 65535)

    def test_min_valid_port_is_accepted(self):
        args = self._parse(["--port", "1"])
        self.assertEqual(args.port, 1)

    def test_env_port_range_matches_cli_range(self):
        """CLI 的合法区间应与环境变量一致（1-65535）。"""
        self.assertEqual(wss._env_int("__unset__", 18923, minimum=1, maximum=65535), 18923)
        os.environ["__PORT_TEST__"] = "70000"
        try:
            self.assertEqual(wss._env_int("__PORT_TEST__", 18923), 18923)
        finally:
            del os.environ["__PORT_TEST__"]


if __name__ == "__main__":
    unittest.main(verbosity=2)

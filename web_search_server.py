#!/usr/bin/env python3
"""
Anthropic Messages API 兼容的搜索服务器

这是一个简单的本地搜索服务器，用于测试 deepseek-harness 的 web_search 功能。
它实现了 Anthropic Messages API 协议，支持 web_search_20250305 server tool。

启动方式:
    python3 web_search_server.py [--host 127.0.0.1] [--port 18923] [--api-key your-key]

环境变量:
    DEEPSEEK_API_KEY  - API 密钥（可选）
    SEARCH_SERVER_HOST - 绑定地址，默认 127.0.0.1（仅本机访问）
    SEARCH_SERVER_PORT - 端口号，默认 18923
"""

import argparse
import hmac
import json
import os
import re
import sys
import threading
import time
import time as _time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


# 默认配置
# doc/cli.md 与 doc/03-启动.md 都声明 SEARCH_SERVER_PORT 可覆盖端口；
# 此前 DEFAULT_PORT 只写死 18923，环境变量被完全忽略。
def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int = 65535) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError, OverflowError):
        return default
    # 数字但超出端口范围时 HTTPServer 绑定会抛异常导致服务起不来，回退到默认值
    return value if minimum <= value <= maximum else default


DEFAULT_PORT = _env_int("SEARCH_SERVER_PORT", 18923)
DEFAULT_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEFAULT_CORS_ORIGIN = os.environ.get("SEARCH_SERVER_CORS_ORIGIN", "*")

# 请求体上限与读取超时：rfile.read() 本身没有超时，而 HTTPServer 是单线程的，
# 一个只声明大 Content-Length 却不发正文的请求就能把整个服务挂住 (CWE-400)
MAX_BODY_SIZE = 1 * 1024 * 1024
BODY_READ_TIMEOUT = 10

# 单条请求日志里 body 最多保留的字符数。请求体本身允许到 MAX_BODY_SIZE
# (1 MiB)，若原样存进日志，_max_log_size=1000 条满 body 的日志会占用约
# 1 GiB 内存，「防止长期运行内存无限增长」的意图完全落空 (CWE-400)。
# 日志只用于排查问题，截断后仍能看出请求的大致形态。
LOG_BODY_MAX_CHARS = 4096


# === Rate Limiting ===

MAX_REQUESTS_PER_MINUTE = 30  # 每 IP 每分钟最大请求数
_request_counts: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(client_ip: str) -> bool:
    now = _time.time()
    _request_counts[client_ip] = [t for t in _request_counts[client_ip] if now - t < 60]
    if len(_request_counts[client_ip]) >= MAX_REQUESTS_PER_MINUTE:
        return False
    _request_counts[client_ip].append(now)
    return True


class SearchRequestHandler(BaseHTTPRequestHandler):
    """处理搜索请求的 HTTP 处理器"""

    log_lock = threading.Lock()

    _max_log_size: int = 1000  # 防止长期运行内存无限增长

    @property
    def request_log(self) -> list[dict[str, Any]]:
        """请求日志挂在 HTTPServer 实例上，而不是 Handler 实例上。

        BaseHTTPRequestHandler 每处理一个请求都会被重新实例化，若把日志
        作为实例变量，POST 写入的记录随该请求结束即被丢弃，GET /log 与
        /stats 永远只能看到 0 条记录。
        """
        log = getattr(self.server, "request_log", None)
        if log is None:
            log = []
            self.server.request_log = log
        return log

    @classmethod
    def _truncate_for_log(cls, value: Any, max_chars: int = LOG_BODY_MAX_CHARS) -> Any:
        """把请求体缩到日志可接受的体积。

        日志保留条数上限是 _max_log_size(1000)，而请求体上限是
        MAX_BODY_SIZE(1 MiB)。两者相乘意味着日志最坏可占用约 1 GiB 内存，
        与「防止长期运行内存无限增长」的注释意图相反。

        这里按**整体字符预算**截断（而不是逐个字符串截断）：一个 1 MiB 的
        请求体可能由上千个小字段组成，逐字段截断并不能显著降低体积。

        原始 request_data 不受影响，响应仍按完整内容生成。
        """
        try:
            size = len(json.dumps(value, ensure_ascii=False))
        except (TypeError, ValueError):
            # 含不可 JSON 序列化的对象（如 object()）：整个请求体虽然通过了
            # json.loads，但存入日志后再由 GET /log 做 json.dumps 会失败，
            # 导致 /log 端点 500。此处退化为 repr 字符串。
            return repr(value)[:max_chars]
        if size <= max_chars:
            return value
        return cls._truncate_value(value, max_chars)

    @classmethod
    def _truncate_value(cls, value: Any, budget: int) -> Any:
        """在总字符预算内截断嵌套结构，budget 会随消耗递减。"""
        if budget <= 0:
            return "...[truncated]"
        if isinstance(value, str):
            if len(value) <= budget:
                return value
            return value[:budget] + f"...[truncated {len(value) - budget} chars]"
        if isinstance(value, list):
            out: list[Any] = []
            remaining = budget
            for index, item in enumerate(value):
                if remaining <= 0:
                    out.append(f"...[truncated {len(value) - index} items]")
                    break
                truncated = cls._truncate_value(item, remaining)
                remaining -= cls._approx_size(truncated)
                out.append(truncated)
            return out
        if isinstance(value, dict):
            out_dict: dict[Any, Any] = {}
            remaining = budget
            for index, (key, item) in enumerate(value.items()):
                if remaining <= 0:
                    out_dict["...truncated..."] = f"{len(value) - index} more keys"
                    break
                truncated = cls._truncate_value(item, remaining)
                remaining -= cls._approx_size(truncated)
                out_dict[key] = truncated
            return out_dict
        if value is None or isinstance(value, (bool, int, float)):
            return value
        # 其它类型（如 object()）在最终的 json.dumps 中无法序列化，
        # 统一转成字符串，保证 GET /log 的响应始终能正常编码。
        return str(value)

    @staticmethod
    def _approx_size(value: Any) -> int:
        """估算截断后片段占用的字符数。"""
        if isinstance(value, str):
            return len(value)
        try:
            return len(json.dumps(value, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            return 0

    def log_message(self, format: str, *args: Any) -> None:
        """覆盖默认日志输出"""
        print(f"[SearchServer] {args[0]}", file=sys.stderr, flush=True)

    def _send_json_response(self, status_code: int, data: dict[str, Any]) -> None:
        """发送 JSON 响应"""
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        cors_origin = getattr(self.server, "cors_origin", DEFAULT_CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Origin", cors_origin)
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    def _check_auth(self) -> bool:
        """检查 API 密钥认证"""
        api_key = self.headers.get("X-Api-Key", "") or self.headers.get("Authorization", "").replace("Bearer ", "")
        required_key = getattr(self.server, "api_key", "")

        if not required_key:
            return True  # 未设置密钥时允许所有请求
        # compare_digest 的 str 重载只接受 ASCII；请求头可携带任意 Unicode，
        # 直接比较会在非 ASCII key 上抛 TypeError 并让连接断开。统一编码后再比。
        return hmac.compare_digest(api_key.encode("utf-8"), required_key.encode("utf-8"))

    def do_OPTIONS(self) -> None:
        """处理 CORS 预检请求"""
        cors_origin = getattr(self.server, "cors_origin", DEFAULT_CORS_ORIGIN)
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", cors_origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Api-Key, anthropic-version")
        self.end_headers()

    def do_GET(self) -> None:
        """处理 GET 请求"""
        if self.path == "/health" or self.path == "/":
            self._send_json_response(
                200,
                {
                    "status": "ok",
                    "service": "web-search-server",
                    "version": "1.0.0",
                    "supported_tools": ["web_search_20250305"],
                },
            )
        elif self.path == "/log":
            # Require authentication for sensitive endpoints (CWE-306)
            if not self._check_auth():
                self._send_json_response(401, {"error": "Unauthorized"})
                return
            with self.log_lock:
                self._send_json_response(
                    200, {"total_requests": len(self.request_log), "requests": self.request_log[-20:]}
                )
        elif self.path == "/stats":
            # Require authentication for sensitive endpoints (CWE-306)
            if not self._check_auth():
                self._send_json_response(401, {"error": "Unauthorized"})
                return
            with self.log_lock:
                self._send_json_response(
                    200,
                    {
                        "total_requests": len(self.request_log),
                        "api_key_set": bool(getattr(self.server, "api_key", "")),
                        "endpoint": "/messages",
                    },
                )
        else:
            self._send_json_response(404, {"error": "Not found"})

    def do_POST(self) -> None:
        """处理 POST 请求"""
        # 速率限制检查
        client_ip = self.client_address[0]
        if not _check_rate_limit(client_ip):
            self._send_json_response(429, {"error": "Too many requests. Please try again later."})
            return
        if self.path != "/messages":
            self._send_json_response(404, {"error": "Not found"})
            return

        # 检查认证
        if not self._check_auth():
            self._send_json_response(401, {"error": "Unauthorized"})
            return

        # 读取请求体：先校验长度，再带超时读取，避免单请求挂死整个服务
        raw_length = self.headers.get("Content-Length", "0")
        try:
            content_length = int(raw_length)
        except (TypeError, ValueError):
            self._send_json_response(400, {"error": "Invalid Content-Length"})
            return
        if content_length < 0 or content_length > MAX_BODY_SIZE:
            self._send_json_response(413, {"error": "Request body too large or invalid"})
            return
        try:
            self.connection.settimeout(BODY_READ_TIMEOUT)
            body = self.rfile.read(content_length)
        except (TimeoutError, OSError):
            self._send_json_response(408, {"error": "Request body read timed out"})
            return

        try:
            request_data = json.loads(body)
        except json.JSONDecodeError:
            self._send_json_response(400, {"error": "Invalid JSON"})
            return

        # 记录请求（对敏感头脱敏）
        _SENSITIVE_HEADERS = {"authorization", "x-api-key", "cookie", "x-auth-token"}
        sanitized_headers = {k: ("***" if k.lower() in _SENSITIVE_HEADERS else v) for k, v in self.headers.items()}
        logged_body = self._truncate_for_log(request_data)
        with self.log_lock:
            self.request_log.append(
                {
                    "timestamp": time.time(),
                    "method": "POST",
                    "path": "/messages",
                    "headers": sanitized_headers,
                    "body": logged_body,
                }
            )
            # 防止长期运行内存无限增长
            if len(self.request_log) > self._max_log_size:
                del self.request_log[: -self._max_log_size]

        # 处理请求
        try:
            response = self._handle_search_request(request_data)
            self._send_json_response(200, response)
        except (TypeError, AttributeError, KeyError) as e:
            # 请求体结构非法（字段类型不符等）：明确回 400，而不是让连接断开
            print(f"[SearchServer] Invalid request structure: {e}", file=sys.stderr, flush=True)
            self._send_json_response(400, {"error": "invalid request structure"})
        except (OSError, ValueError, RuntimeError, ConnectionError, TimeoutError) as e:
            print(f"[SearchServer] Error handling request: {e}", file=sys.stderr, flush=True)
            self._send_json_response(500, {"error": "internal server error"})

    def _handle_search_request(self, request_data: dict[str, Any]) -> dict[str, Any]:
        """处理搜索请求"""
        messages = request_data.get("messages", [])
        tools = request_data.get("tools", [])
        model = request_data.get("model", "unknown")
        # 请求体来自用户 JSON，元素可能不是对象。此前对非 dict 元素调用
        # .get() 会抛 AttributeError，do_POST 未捕获，客户端只拿到断开的连接。
        if not isinstance(messages, list):
            messages = []
        if not isinstance(tools, list):
            tools = []

        # 检查是否有 web_search tool
        search_tool = None
        for tool in tools:
            if isinstance(tool, dict) and tool.get("type") == "web_search_20250305":
                search_tool = tool
                break

        if not search_tool:
            return {
                "id": f"msg_{int(time.time())}",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": "No web search tool configured."}],
                "model": model,
                "stop_reason": "end_turn",
                "stop_sequence": None,
            }

        # 提取搜索查询；没有可用用户消息时不能拿占位词去发起真实搜索，
        # 否则会返回与请求完全无关的搜索结果。
        query = self._extract_query(messages)
        if not query:
            return {
                "id": f"msg_{int(time.time())}",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": "No usable user message found to derive a search query."}],
                "model": model,
                "stop_reason": "end_turn",
                "stop_sequence": None,
            }

        # 执行搜索：max_uses 来自请求体，可能是字符串/None/负数/inf，
        # 直接传给 _perform_real_search 会在 len(results) >= max_results 处抛 TypeError
        try:
            max_uses = max(1, int(search_tool.get("max_uses", 5)))
        except (TypeError, ValueError, OverflowError):
            max_uses = 5
        results = self._perform_real_search(query, max_uses)

        # 构建响应
        return self._build_search_response(results, query, search_failed=results is None)

    def _extract_query(self, messages: list) -> str:
        """从消息中提取搜索查询（反向遍历取最近用户消息）"""
        for msg in reversed(messages):
            if not isinstance(msg, dict):
                continue
            if msg.get("role") == "user":
                content = msg.get("content", [])
                if isinstance(content, str):
                    if not content.strip():
                        continue
                    match = re.search(r"Perform a web search for the query: (.+)", content)
                    if match:
                        return match.group(1)
                    return content
                if isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            text = item.get("text", "")
                            # 多段 content 中前面的空/非字符串 text 块不代表用户意图，
                            # 直接返回会让整条消息被判为"无可用用户消息"而放弃搜索
                            if not isinstance(text, str) or not text.strip():
                                continue
                            match = re.search(r"Perform a web search for the query: (.+)", text)
                            if match:
                                return match.group(1)
                            return text
        return ""

    def _perform_real_search(self, query: str, max_results: int) -> list[dict[str, Any]]:
        """执行真实搜索（使用 DuckDuckGo）"""
        try:
            max_results = max(1, int(max_results))
        except (TypeError, ValueError, OverflowError):
            max_results = 5
        try:
            import urllib.parse
            import urllib.request

            encoded_query = urllib.parse.quote(query)
            url = f"https://html.duckduckgo.com/html/?q={encoded_query}"

            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "text/html",
                },
            )

            # URL 由固定 https 前缀 + quote(query) 拼成，不可能是 file:/自定义 scheme
            with urllib.request.urlopen(req, timeout=5) as response:  # noqa: S310
                html = response.read().decode("utf-8", errors="ignore")

            results = []
            # 解析搜索结果 — 以链接为锚点切块，避免链接/摘要索引错位。
            # DuckDuckGo HTML 版每条结果有一个 result__a 链接，摘要位于它之后、
            # 下一条链接之前。旧实现用 <div class="result"> 切块，页面结构变化
            # （容器改名、无容器、嵌套 div）时会退化成把整个 HTML 当一块，
            # 只取到第一条结果，max_results 也随之失效。
            link_re = re.compile(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
            snippet_re = re.compile(r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>', re.DOTALL)
            tag_re = re.compile(r"<[^>]+>")

            matches = list(link_re.finditer(html))
            blocks = [
                html[m.start() : matches[i + 1].start() if i + 1 < len(matches) else len(html)]
                for i, m in enumerate(matches)
            ]

            for block in blocks:
                if len(results) >= max_results:
                    break
                link_match = link_re.search(block)
                if not link_match:
                    continue
                raw_href = link_match.group(1)
                raw_title = link_match.group(2)

                # 从 DDG 重定向链接 /l/?uddg=URL&... 中提取真实 URL
                actual_url = raw_href
                parsed_qs = urllib.parse.urlparse(raw_href).query
                if parsed_qs:
                    params = urllib.parse.parse_qs(parsed_qs)
                    uddg = params.get("uddg", [None])[0]
                    if uddg:
                        actual_url = urllib.parse.unquote(uddg)
                elif raw_href.startswith("/"):
                    # 相对路径但无 uddg 参数，丢弃
                    continue

                # 清理 HTML 标签和实体
                clean_title = tag_re.sub("", raw_title).strip()
                clean_title = (
                    clean_title.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                )

                snippet_match = snippet_re.search(block)
                clean_snippet = ""
                if snippet_match:
                    clean_snippet = tag_re.sub("", snippet_match.group(1)).strip()
                    clean_snippet = (
                        clean_snippet.replace("&amp;", "&")
                        .replace("&lt;", "<")
                        .replace("&gt;", ">")
                        .replace("&quot;", '"')
                    )

                results.append({"url": actual_url, "title": clean_title, "snippet": clean_snippet, "page_age": None})

            return results

        except (OSError, ValueError, RuntimeError, ConnectionError, TimeoutError) as e:
            print(f"[SearchServer] Real search failed: {e}", file=sys.stderr, flush=True)
            return None

    def _build_search_response(
        self, results: list[dict[str, Any]] | None, query: str, search_failed: bool = False
    ) -> dict[str, Any]:
        """构建 Anthropic Messages API 格式的响应

        Args:
            results: 搜索结果列表；None 表示搜索本身失败（区别于空列表 []）
            query: 搜索查询
            search_failed: 搜索是否失败，用于生成不同的提示文本
        """
        # 搜索失败时返回明确错误提示，避免 AI 误判为"无结果"
        if search_failed:
            return {
                "id": f"msg_{int(time.time())}",
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "text",
                        "text": f"Web search for '{query}' failed (search engine unreachable or timed out). Please retry later.",
                        "citations": [],
                    },
                    {"type": "web_search_tool_result", "content": []},
                ],
                "model": "web-search-server",
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": len(query.split()), "output_tokens": 0},
            }

        # results 为空列表或非空列表时正常处理
        if results is None:
            results = []

        # 构建 citations
        citations = []
        for result in results:
            citations.append(
                {
                    "type": "web_search_result_location",
                    "url": result["url"],
                    "cited_text": result.get("snippet", "")[:200],
                }
            )

        # 构建搜索结果 block
        search_results = []
        for result in results:
            item: dict[str, Any] = {
                "type": "web_search_result",
                "url": result["url"],
            }
            if result.get("title"):
                item["title"] = result["title"]
            if result.get("page_age"):
                item["page_age"] = result["page_age"]
            search_results.append(item)

        # 构建完整响应
        return {
            "id": f"msg_{int(time.time())}",
            "type": "message",
            "role": "assistant",
            "content": [
                {"type": "text", "text": f"Found {len(results)} sources for '{query}'.", "citations": citations},
                {"type": "web_search_tool_result", "content": search_results},
            ],
            "model": "web-search-server",
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": len(query.split()), "output_tokens": len(citations)},
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Anthropic-compatible Web Search Server")
    parser.add_argument(
        "--host",
        type=str,
        default=os.getenv("SEARCH_SERVER_HOST", "127.0.0.1"),
        help="Host to bind (default: 127.0.0.1, env: SEARCH_SERVER_HOST)",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to listen on (default: {DEFAULT_PORT})")
    parser.add_argument("--api-key", type=str, default=None, help="API key for authentication")
    parser.add_argument(
        "--cors-origin",
        type=str,
        default=None,
        help="CORS Access-Control-Allow-Origin (default: * or SEARCH_SERVER_CORS_ORIGIN env)",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()

    host = args.host
    port = args.port
    api_key = args.api_key or DEFAULT_API_KEY
    cors_origin = args.cors_origin or DEFAULT_CORS_ORIGIN

    server = HTTPServer((host, port), SearchRequestHandler)
    server.api_key = api_key
    server.cors_origin = cors_origin
    server.request_log = []

    print(f"[SearchServer] Starting on http://{host}:{port}", flush=True)
    print(f"[SearchServer] API key {'set' if api_key else 'not set'}", flush=True)
    print(f"[SearchServer] CORS origin: {cors_origin}", flush=True)
    print("[SearchServer] Endpoints:", flush=True)
    print("  POST /messages  - Search endpoint (Anthropic Messages API)", flush=True)
    print("  GET  /health    - Health check", flush=True)
    print("  GET  /log       - Request log", flush=True)
    print("  GET  /stats     - Server stats", flush=True)
    print()

    try:
        # 注册 graceful shutdown 信号处理 (CWE-404)
        import signal as _signal

        def _graceful_shutdown(signum, frame):
            print(f"[SearchServer] 收到信号 {signum}, 正在优雅关闭...", flush=True)
            # HTTPServer.shutdown() 必须由 serve_forever() 之外的线程调用；
            # 在信号处理函数（运行于主线程）里直接调用会死锁，SIGTERM 后进程不退出。
            threading.Thread(target=server.shutdown, daemon=True).start()

        _signal.signal(_signal.SIGTERM, _graceful_shutdown)
        _signal.signal(_signal.SIGINT, _graceful_shutdown)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SearchServer] Stopped", flush=True)
    finally:
        # SIGTERM/SIGINT 下 serve_forever() 会正常返回，只有 KeyboardInterrupt
        # 分支清理会漏掉：必须保证监听 socket 关闭，否则端口无法重新绑定。
        server.server_close()


if __name__ == "__main__":
    main()

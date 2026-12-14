"""测试用的假服务：本机 SMTP、OpenAI 兼容的模型接口、官方通知网页、内存凭据存储。"""
from __future__ import annotations

import json
import threading
import time
from email.parser import Parser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


# ---------------------------------------------------------------- 凭据


def make_memory_keyring():
    """测试用的内存凭据存储（keyring 要求传入 KeyringBackend 的实例）。"""
    from keyring.backend import KeyringBackend

    class MemoryKeyring(KeyringBackend):
        priority = 1

        def __init__(self) -> None:
            super().__init__()
            self.store: dict[tuple[str, str], str] = {}

        def get_password(self, service: str, username: str):
            return self.store.get((service, username))

        def set_password(self, service: str, username: str, password: str) -> None:
            self.store[(service, username)] = password

        def delete_password(self, service: str, username: str) -> None:
            self.store.pop((service, username), None)

    return MemoryKeyring()


# ---------------------------------------------------------------- SMTP


class FakeSmtp:
    """最小 SMTP 服务器（支持 EHLO / AUTH LOGIN / MAIL / RCPT / DATA / QUIT）。"""

    def __init__(self, fail: bool = False) -> None:
        import socket

        self.messages: list[dict] = []
        self.fail = fail
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self._stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        import socket

        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn) -> None:  # noqa: ANN001
        import base64
        import socket

        f = conn.makefile("rwb")
        try:
            if self.fail:
                f.write(b"554 Service unavailable\r\n")
                f.flush()
                return
            f.write(b"220 fake.smtp ESMTP\r\n")
            f.flush()
            data_mode = False
            data_lines: list[bytes] = []
            while True:
                line = f.readline()
                if not line:
                    return
                if data_mode:
                    if line.strip() == b".":
                        data_mode = False
                        raw = b"".join(data_lines).decode("utf-8", "replace")
                        from email.header import decode_header, make_header

                        msg = Parser().parsestr(raw)
                        subject = str(make_header(decode_header(msg.get("Subject", ""))))
                        self.messages.append({"subject": subject, "to": msg.get("To", ""), "body": msg.get_payload()})
                        f.write(b"250 OK queued\r\n")
                        f.flush()
                    else:
                        data_lines.append(line)
                    continue
                cmd = line.strip().decode("ascii", "replace").upper()
                if cmd.startswith("EHLO") or cmd.startswith("HELO"):
                    f.write(b"250-fake.smtp\r\n250 AUTH LOGIN\r\n")
                elif cmd.startswith("AUTH"):
                    f.write(b"334 VXNlcm5hbWU6\r\n")
                    f.flush()
                    f.readline()
                    f.write(b"334 UGFzc3dvcmQ6\r\n")
                    f.flush()
                    f.readline()
                    f.write(b"235 Authentication successful\r\n")
                elif cmd.startswith("MAIL FROM"):
                    f.write(b"250 OK\r\n")
                elif cmd.startswith("RCPT TO"):
                    f.write(b"250 OK\r\n")
                elif cmd == "DATA":
                    data_mode = True
                    data_lines = []
                    f.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif cmd == "QUIT":
                    f.write(b"221 Bye\r\n")
                    f.flush()
                    return
                elif cmd == "RSET":
                    f.write(b"250 OK\r\n")
                else:
                    f.write(b"250 OK\r\n")
                f.flush()
        except (OSError, socket.error):
            return
        finally:
            try:
                conn.close()
            except Exception:
                pass
            _ = base64

    def stop(self) -> None:
        self._stop = True
        try:
            self.sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 官方网页


class OfficialPage:
    def __init__(self, html: str, delay: float = 0.0) -> None:
        self.html = html
        self.delay = delay
        self.responding = threading.Event()
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if outer.delay:
                    time.sleep(outer.delay)
                outer.responding.set()
                body = outer.html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):  # noqa: ANN002
                return

            def handle(self):  # noqa: D102
                try:
                    super().handle()
                except (ConnectionResetError, BrokenPipeError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/notice.html"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


# ---------------------------------------------------------------- 模型接口


class FakeLlm:
    """OpenAI 兼容的 /v1/chat/completions。

    行为：第一次调用返回 save_recommendation 工具调用；工具返回后流式输出正文。
    token_delay 用于测试取消；fail 用于测试失败。
    """

    def __init__(self, token_delay: float = 0.0, answer: str = "根据你的档案，建议优先考虑浙江大学。", fail: bool = False, use_tools: bool = True, tool_args: dict | None = None) -> None:
        self.calls: list[dict] = []
        self.token_delay = token_delay
        self.answer = answer
        self.fail = fail
        self.use_tools = use_tools
        self.tool_args = tool_args or {
            "school": "浙江大学", "college": "计算机科学与技术学院", "program": "计算机科学与技术", "batch": "夏令营",
            "reason": "排名与英语均满足", "next_step": "核对材料清单",
        }
        # 第一轮要调用的工具：(名称, 参数字典)。默认调用 save_recommendation。
        self.first_tool = ("save_recommendation", self.tool_args)
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                outer.calls.append(body)
                if outer.fail:
                    self.send_response(500)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not self.path.endswith("/chat/completions"):
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    self._stream(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

            def _chunk(self, obj: dict | None) -> None:
                data = ("data: " + (json.dumps(obj, ensure_ascii=False) if obj is not None else "[DONE]") + "\n\n").encode("utf-8")
                self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def _stream(self, body: dict) -> None:
                base = {"id": "chatcmpl-fake", "object": "chat.completion.chunk", "created": 0, "model": body.get("model", "fake")}
                msgs = body.get("messages", [])
                tools = body.get("tools") or []
                # 是否已经拿到 save_recommendation 的结果（按 tool_call_id 判断，langchain 不会带 name 字段）
                tool_done = any(m.get("role") == "tool" and m.get("tool_call_id") == "call_1" for m in msgs)
                tool_names = [t.get("function", {}).get("name") for t in tools]
                first_name, first_args = outer.first_tool
                if outer.use_tools and not tool_done and first_name in tool_names:
                    args = json.dumps(first_args, ensure_ascii=False)
                    self._chunk({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "", "tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": first_name, "arguments": args}}]}, "finish_reason": None}]})
                    self._chunk({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
                    self._chunk(None)
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    return
                self._chunk({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]})
                text = outer.answer
                i = 0
                while i < len(text):
                    piece = text[i : i + 4]
                    i += 4
                    if outer.token_delay:
                        time.sleep(outer.token_delay)
                    self._chunk({**base, "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]})
                self._chunk({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18}})
                self._chunk(None)
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def log_message(self, *a):  # noqa: ANN002
                return

            def handle(self):  # noqa: D102
                try:
                    super().handle()
                except (ConnectionResetError, BrokenPipeError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()

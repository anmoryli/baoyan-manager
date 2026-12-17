"""供应商连接只走固定的 HTTPS 地址，密钥保存在加密配置中。"""

import http.client
import ipaddress
import json
import os
import socket

from cryptography.fernet import Fernet, InvalidToken

HOST = "api.siliconflow.cn"


class Failure(Exception):
    def __init__(self, status=502, label="供应商响应异常", retry=60):
        self.status, self.label, self.retry = status, label, retry


def cipher():
    try:
        return Fernet(os.environ.get("BYQ_OPS_AI_KEY", ""))
    except ValueError:
        raise Failure(503, "请检查服务器主密钥") from None


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # 校验后直接连接同一 IP，TLS 仍按供应商域名验签。
        for family, kind, proto, _, addr in socket.getaddrinfo(
            HOST, 443, type=socket.SOCK_STREAM
        ):
            if not ipaddress.ip_address(addr[0]).is_global:
                continue
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(self.timeout)
                try:
                    sock.connect(addr)
                except OSError:
                    continue
                self.sock = self._context.wrap_socket(sock, server_hostname=HOST)
                return
        raise Failure()


def send(row, body):
    conn = PublicHTTPS(HOST, timeout=90)
    keep_open = False
    try:
        token = cipher().decrypt(row["secret"]).decode()
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(body).encode(),
            {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status in (401, 403):
            raise Failure(503, "密钥异常，请轮换")
        if response.status == 429:
            value = response.getheader("Retry-After", "")
            raise Failure(
                429,
                "供应商限流",
                int(value) if value.isdigit() and len(value) < 6 else 60,
            )
        if response.status != 200:
            raise Failure()
        # 持久连接必须等调用方读完响应再释放。
        keep_open = True
        return Reply(conn, response)
    except InvalidToken:
        raise Failure(503, "主密钥不匹配") from None
    except TimeoutError:
        raise Failure(504, "供应商超时") from None
    except (OSError, http.client.HTTPException):
        raise Failure() from None
    finally:
        if not keep_open:
            conn.close()


class Reply:
    def __init__(self, conn, response):
        self.conn, self.response = conn, response

    def __enter__(self):
        return self.response

    def __exit__(self, *_):
        self.close()

    def __iter__(self):
        return iter(self.response)

    def close(self):
        self.response.close()
        self.conn.close()


def frames(response):
    """逐条读取标准单行 SSE，只有收到结束标记才算成功。"""
    for line in response:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            yield b"data: [DONE]\n\n"
            return
        item = json.loads(data)
        if (
            not isinstance(item, dict)
            or "error" in item
            or not isinstance(item.get("choices"), list)
        ):
            raise Failure()
        yield b"data: " + data + b"\n\n"
    raise Failure()


ERRORS = (Failure, OSError, http.client.HTTPException, ValueError)

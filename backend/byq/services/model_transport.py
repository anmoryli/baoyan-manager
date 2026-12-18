"""校验服务器的流式响应，保留已收到的回答，遇到中断立即报错。"""
import json
import logging
import time
import uuid

import httpx


def _repair_text(value):
    """还原服务器旧版把 UTF-8 字节当 latin-1 解码再编码的双重乱码。

    旧版 ops-backend 用 requests 读 SSE，对没有 charset 的 text/event-stream
    按 ISO-8859-1 解码，再按 UTF-8 输出，中文会变成 "ä¸­" 这种。
    正常中文字符码位大于 0xFF，无法按 latin-1 编码，所以不会被误还原。
    """
    if isinstance(value, str):
        try:
            return value.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return value
    if isinstance(value, list):
        return [_repair_text(item) for item in value]
    if isinstance(value, dict):
        return {key: _repair_text(item) for key, item in value.items()}
    return value


class ConfirmedStream(httpx.SyncByteStream):
    def __init__(self, response):
        self.response = response

    def __iter__(self):
        # 网络分块可能切断 UTF-8 字符，用解码后的空行划分事件。
        lines = []
        for line in self.response.iter_lines():
            if line:
                lines.append(line)
                continue
            data = "\n".join(s[5:].lstrip() for s in lines if s.startswith("data:"))
            failed = any(s.startswith("event:") and s[6:].strip() == "error" for s in lines)
            lines.clear()
            if failed:
                raise RuntimeError("模型服务中断了回答，已保留收到的内容。")
            if not data:
                continue
            if data == "[DONE]":
                yield b"data: [DONE]\n\n"
                return
            try:
                frame = json.loads(data)
            except ValueError:
                logging.warning("已忽略无法解析的模型响应帧")
                continue
            if isinstance(frame, dict) and "error" in frame:
                raise RuntimeError("模型服务返回错误，回答未完成。")
            if isinstance(frame, dict):
                frame = _repair_text(frame)
                yield ("data: " + json.dumps(frame, ensure_ascii=False) + "\n\n").encode()
        raise RuntimeError("连接提前关闭，未收到回答结束标记。")

    def close(self):
        self.response.close()


class ModelTransport(httpx.HTTPTransport):
    def handle_request(self, request):
        # 同一次推理只分配一个幂等键。仅在还没开始输出时重试。
        request.headers["Idempotency-Key"] = str(uuid.uuid4())
        request.headers["Accept-Encoding"] = "identity"
        request.read()
        response = super().handle_request(request)
        if response.status_code in (429, 502, 503, 504):
            delay = response.headers.get("Retry-After", "1")
            if delay.isdecimal() and len(delay) <= 3 and int(delay) <= 30:
                logging.warning("推理接口 HTTP %s，按原幂等键重试一次", response.status_code)
                response.close()
                time.sleep(int(delay))
                response = super().handle_request(request)
        if response.status_code == 200 and json.loads(request.content).get("stream"):
            return httpx.Response(200, headers=response.headers, stream=ConfirmedStream(response))
        return response

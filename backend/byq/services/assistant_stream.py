"""模型传输层。增量读取文本和工具参数，取消任务时同步结束 HTTP 读取。"""
import json
import logging
import ssl
from uuid import uuid4

import httpx

from .model_transport import _repair_text


async def _frames(response):
    if "text/event-stream" not in response.headers.get("content-type", ""):
        raw = await response.aread()
        yield json.loads(raw)
        return
    lines = []
    async for line in response.aiter_lines():
        if line.startswith("data:"):
            lines.append(line[5:].lstrip())
        elif line == "" and lines:
            raw = "\n".join(lines)
            lines.clear()
            if raw == "[DONE]":
                return
            yield json.loads(raw)
    raise RuntimeError("模型连接提前中断，已保留收到的文字")


async def complete(cfg, messages, tools, token):
    headers = {"Accept": "text/event-stream", "Accept-Encoding": "identity"}
    if not cfg.get("anonymous"):
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    if "revision" in cfg:
        headers.update({"X-Config-Revision": str(cfg["revision"]), "Idempotency-Key": uuid4().hex})
    payload = {"model": cfg["model"], "messages": messages, "stream": True}
    if tools:
        payload["tools"] = tools
    if cfg.get("max_output_tokens"):
        payload["max_tokens"] = cfg["max_output_tokens"]
    verify = ssl.create_default_context(cafile=cfg["ca"]) if cfg.get("ca") else True
    calls = {}
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    async with httpx.AsyncClient(timeout=float(cfg.get("timeout", 120)), verify=verify,
                                 trust_env=False, follow_redirects=False) as client:
        async with client.stream("POST", url, json=payload, headers=headers) as res:
            if res.status_code != 200:
                # 上游拒绝时把状态码和它自己的错误说明带出来，省得只看到一个数字猜原因。
                raw = ""
                try:
                    raw = (await res.aread()).decode("utf-8", "replace")[:500]
                except Exception:
                    pass
                logging.warning("模型请求被拒 HTTP %s mode=%s 响应=%s",
                                res.status_code, cfg.get("mode"), raw)
                message = ""
                try:
                    error = json.loads(raw).get("error") or {}
                    message = error.get("message") if isinstance(error, dict) else ""
                except Exception:
                    message = ""
                suffix = ("：" + message[:160]) if isinstance(message, str) and message.strip() else ""
                raise RuntimeError(f"模型服务返回 HTTP {res.status_code}{suffix}，请检查模型设置")
            async for frame in _frames(res):
                if frame.get("error"):
                    raise RuntimeError("模型服务中断了回答")
                if not frame.get("choices"):
                    continue
                choice = frame["choices"][0]
                delta = choice.get("delta") or choice.get("message") or {}
                text = delta.get("content")
                if isinstance(text, str) and text:
                    token(_repair_text(text) if "revision" in cfg else text)
                # 模型可能分多帧交错发来多个工具的参数，收齐后再校验和执行。
                for i, chunk in enumerate(delta.get("tool_calls") or []):
                    idx = chunk.get("index", i)
                    if idx not in calls and len(calls) >= 6:
                        raise RuntimeError("本轮工具请求过多，请缩小问题范围")
                    call = calls.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    if chunk.get("id"):
                        call["id"] = chunk["id"]
                    fn = chunk.get("function") or {}
                    for key in ("name", "arguments"):
                        call["function"][key] += fn.get(key) or ""
                    if len(call["function"]["arguments"]) > 65536:
                        raise RuntimeError("工具参数过长")
    return list(calls.values())

"""学生端从已绑定的服务获取模型能力，设备令牌留在本机后端。"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from .. import config

BUNDLED_CONFIG = Path(__file__).resolve().parent.parent / "data" / "ai_api.json"
RUNTIME_CONFIG = config.DATA_DIR / "ai_api.json"


class NotConfigured(RuntimeError):
    pass


def _read(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


# 只缓存一份公开配置用于 304 校验，断网时不复用它。令牌换了就重新取。
_cached = None
UNAVAILABLE = "AI 服务暂不可用，请稍后重试。"


def _unavailable(reason=UNAVAILABLE):
    return dict(base_url="", model="", api_key="", timeout=120, reason=reason, source="server")


def _managed(server, token, ca):
    import hashlib
    import requests
    global _cached

    identity = (server, hashlib.sha256(token.encode()).digest())
    previous = _cached
    headers = {"Authorization": "Bearer " + token}
    if previous and previous[0] == identity and previous[1]:
        headers["If-None-Match"] = previous[1]
    try:
        # 与激活请求保持一致，设备令牌不经过系统代理或重定向。
        with requests.Session() as session:
            session.trust_env = False
            res = session.get(server + "/api/v1/ai/config", headers=headers,
                              timeout=5, allow_redirects=False, verify=ca or True)
        if res.status_code in (401, 403):
            return _unavailable("设备授权失效，请到数据与隐私重新激活或联系管理员。")
        if res.status_code == 304 and "If-None-Match" in headers:
            data = previous[2]
        elif res.status_code == 200:
            data = res.json()
            if not isinstance(data, dict):
                raise ValueError("配置格式错误")
        else:
            logging.warning("获取模型配置失败 HTTP %s", res.status_code)
            return None
        if data.get("enabled") is False:
            _cached = None
            return _unavailable()
        if (data.get("enabled") is not True or data.get("mode") not in ("json_local", "native")
                or not isinstance(data.get("model"), str) or not data["model"].strip()
                or data.get("chat_path", "/api/v1/ai/chat/completions") != "/api/v1/ai/chat/completions"):
            raise ValueError("模型配置字段异常")
        cfg = dict(base_url=server + "/api/v1/ai", model=data["model"], api_key=token,
                   timeout=int(data.get("client_timeout_seconds", 120)), revision=int(data["revision"]),
                   mode=data["mode"], source="server", ca=ca, max_output_tokens=int(data.get("max_output_tokens", 4096)))
        if cfg["timeout"] <= 0 or cfg["max_output_tokens"] <= 0:
            raise ValueError("配置限制异常")
        if res.status_code == 200:
            _cached = (identity, res.headers.get("ETag"), data)
        return cfg
    except (requests.RequestException, ValueError, TypeError, KeyError, OSError) as exc:
        logging.warning("无法确认服务器模型，检查本机配置 %s", type(exc).__name__)
        return None


def load_config() -> dict:
    from . import sync

    # 激活时绑定的地址决定令牌归属，环境变量不能把它转给其他服务器。
    device = sync.get_config()
    server = device["server_url"].rstrip("/")
    if (server == sync.PUBLIC_SERVER or server.startswith("https://")) and device["enrolled"]:
        token = sync._get_token(device["client_id"])
        if token:
            managed = _managed(server, token, device["ca_cert_path"])
            if managed is not None:
                return managed
    cfg = _local_config()
    cfg["source"] = "local"
    return cfg


def _local_config() -> dict:
    cfg = {"base_url": "", "api_key": "", "model": "", "timeout": 120}
    bundled = _read(BUNDLED_CONFIG)
    cfg.update({k: v for k, v in bundled.items() if k in cfg})
    cfg.update({k: v for k, v in _read(RUNTIME_CONFIG).items() if k in cfg})
    for key, env in (("base_url", "BYQ_AI_BASE_URL"), ("api_key", "BYQ_AI_API_KEY"), ("model", "BYQ_AI_MODEL")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg["base_url"] = (cfg.get("base_url") or "").strip().rstrip("/")
    cfg["api_key"] = (cfg.get("api_key") or "").strip()
    cfg["model"] = (cfg.get("model") or "").strip()
    # 用户切换到其他服务时，随包密钥只能发给原来的接口。
    if cfg["api_key"] and cfg["api_key"] == bundled.get("api_key") and cfg["base_url"] != bundled.get("base_url", "").rstrip("/"):
        cfg["api_key"] = ""
    if not cfg["api_key"] and not cfg["base_url"] and os.name == "nt" and (config.DATA_DIR / "local-model.enabled").exists():
        import keyring
        cfg.update(base_url="https://api.siliconflow.cn/v1", model="tencent/Hunyuan-MT-7B",
                   api_key=keyring.get_password(config.KEYRING_SERVICE, "local-model") or "")
    return cfg


def is_configured(cfg: dict | None = None) -> bool:
    c = cfg or load_config()
    return bool(c.get("base_url") and c.get("api_key") and c.get("model"))


def save_runtime_config(data: dict) -> dict:
    cur = _read(RUNTIME_CONFIG)
    for k in ("base_url", "api_key", "model"):
        if k in data and data[k] is not None:
            cur[k] = str(data[k]).strip()
    RUNTIME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME_CONFIG.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return status()


def status() -> dict:
    c = load_config()
    return {
        "configured": is_configured(c),
        "base_url": c["base_url"],
        "model": c["model"],
        "api_key_set": bool(c["api_key"]),
        "source": c["source"],
        "api_key_hint": "" if c["source"] == "server" else (c["api_key"][:3] + "…" + c["api_key"][-3:]) if len(c["api_key"]) >= 8 else ("已填写" if c["api_key"] else ""),
        "reason": "" if is_configured(c) else c.get("reason", UNAVAILABLE),
    }


def ensure_ready() -> dict:
    c = load_config()
    if not is_configured(c):
        raise NotConfigured(c.get("reason", UNAVAILABLE))
    return c


def chat_model(*, snapshot=None, **overrides: Any):
    """返回绑定到远程接口的 LangChain 聊天模型。"""
    c = snapshot or ensure_ready()
    from langchain_openai import ChatOpenAI

    params: dict[str, Any] = {
        "model": c["model"],
        "base_url": c["base_url"],
        "api_key": c["api_key"],
        "temperature": 0.2,
        "timeout": float(c.get("timeout") or 120),
        "max_retries": 1,
    }
    if "revision" in c:
        import httpx
        import ssl
        from .model_transport import ModelTransport

        verify = ssl.create_default_context(cafile=c["ca"]) if c.get("ca") else True
        client = httpx.Client(transport=ModelTransport(verify=verify), follow_redirects=False)
        params.update(default_headers={"X-Config-Revision": str(c["revision"])},
                      http_client=client, max_retries=0)
        overrides["max_tokens"] = min(overrides.get("max_tokens", c["max_output_tokens"]), c["max_output_tokens"])
    params.update(overrides)
    return ChatOpenAI(**params)

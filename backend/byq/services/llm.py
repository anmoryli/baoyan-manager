"""学生端从已绑定的服务获取模型能力，设备令牌留在本机后端。"""
from __future__ import annotations

import json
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


def _managed(server: str) -> dict:
    import requests
    from . import sync

    # 模型代理与现有同步账号共用设备身份，令牌只发送给绑定的 HTTPS 主机。
    unavailable = {"base_url": "", "model": "", "api_key": "", "timeout": 120}
    if not server.startswith("https://") or sync.get_config()["server_url"].rstrip("/") != server:
        return unavailable
    token = sync._get_token(sync.client_id())
    if not token:
        return unavailable
    try:
        res = requests.get(server + "/api/v1/ai/config", headers={"Authorization": "Bearer " + token},
                           timeout=5, allow_redirects=False)
        if res.status_code != 200:
            return unavailable
        data = res.json()
        if not data.get("enabled") or data.get("mode") not in ("json_local", "native"):
            return unavailable
        return {"base_url": server + "/api/v1/ai", "model": data["model"], "api_key": token,
                "timeout": 120, "revision": int(data["revision"]), "mode": data["mode"]}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return unavailable


def load_config() -> dict:
    server = os.environ.get("BYQ_AI_SERVER", "").rstrip("/")
    if server:
        return _managed(server)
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
        "api_key_hint": (c["api_key"][:3] + "…" + c["api_key"][-3:]) if len(c["api_key"]) >= 8 else ("已填写" if c["api_key"] else ""),
        "reason": "" if is_configured(c) else "AI 服务暂不可用",
    }


def ensure_ready() -> dict:
    c = load_config()
    if not is_configured(c):
        raise NotConfigured("AI 服务暂不可用，请稍后重试。")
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
        import uuid
        import httpx
        # 每次模型调用独立生成请求号，避免提取参数和最终回答混用。
        def identify(request):
            request.headers["Idempotency-Key"] = str(uuid.uuid4())
        params.update(default_headers={"X-Config-Revision": str(c["revision"])},
                      http_client=httpx.Client(follow_redirects=False, event_hooks={"request": [identify]}),
                      max_retries=0)
    params.update(overrides)
    return ChatOpenAI(**params)

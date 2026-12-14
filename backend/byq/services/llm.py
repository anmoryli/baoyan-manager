"""AI 模型接口配置（OpenAI 兼容的 /v1/chat/completions）。

接口地址、密钥和模型名默认留空，由使用者填写，优先级从高到低：
  1. 环境变量 BYQ_AI_BASE_URL / BYQ_AI_API_KEY / BYQ_AI_MODEL
  2. 运行时在“设置”页填写（保存在用户数据目录 ai_api.json）
  3. 随包配置文件 byq/data/ai_api.json（打包前填写）
未配置时，AI 功能给出明确提示，其余功能不受影响。
"""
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


def load_config() -> dict:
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
        "reason": "" if is_configured(c) else "尚未配置 AI 接口：请填写接口地址、密钥和模型名",
    }


def ensure_ready() -> dict:
    c = load_config()
    if not is_configured(c):
        raise NotConfigured("尚未配置 AI 接口（接口地址、密钥或模型名为空）。请在“设置 → AI 接口”中填写。")
    return c


def chat_model(**overrides: Any):
    """返回绑定到远程接口的 LangChain 聊天模型。"""
    c = ensure_ready()
    from langchain_openai import ChatOpenAI

    params: dict[str, Any] = {
        "model": c["model"],
        "base_url": c["base_url"],
        "api_key": c["api_key"],
        "temperature": 0.2,
        "timeout": float(c.get("timeout") or 120),
        "max_retries": 1,
    }
    params.update(overrides)
    return ChatOpenAI(**params)

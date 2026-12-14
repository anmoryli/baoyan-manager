"""API 公共部分：统一响应、错误处理、本机令牌校验。"""
from __future__ import annotations

import os
from functools import wraps
from typing import Any, Callable

from flask import Blueprint, jsonify, request

from .. import db


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "error", extra: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.extra = extra or {}


def ok(data: Any = None, **kw: Any):
    payload: dict[str, Any] = {"ok": True}
    if isinstance(data, dict):
        payload.update(data)
    elif data is not None:
        payload["data"] = data
    payload.update(kw)
    return jsonify(payload)


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def query_bool(name: str, default: bool = False) -> bool:
    v = request.args.get(name)
    if v is None:
        return default
    return v.lower() in ("1", "true", "yes", "on")


def handle_errors(fn: Callable):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ApiError as e:
            return jsonify({"ok": False, "error": e.message, "code": e.code, **e.extra}), e.status
        except LookupError as e:
            return jsonify({"ok": False, "error": str(e) or "找不到对象", "code": "not_found"}), 404
        except PermissionError as e:
            return jsonify({"ok": False, "error": str(e), "code": "forbidden"}), 403
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e), "code": "invalid"}), 400
        except RuntimeError as e:
            return jsonify({"ok": False, "error": str(e), "code": "conflict"}), 409
        except Exception as e:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            return jsonify({"ok": False, "error": f"服务器内部错误：{type(e).__name__}: {e}", "code": "internal"}), 500

    return wrapper


def token_required() -> bool:
    expected = os.environ.get("BYQ_TOKEN")
    if not expected:
        return True
    given = request.headers.get("X-Byq-Token") or request.args.get("token") or ""
    return given == expected


def make_blueprint(name: str, prefix: str) -> Blueprint:
    bp = Blueprint(name, __name__, url_prefix=prefix)

    @bp.before_request
    def _auth():
        if not token_required():
            return jsonify({"ok": False, "error": "本机令牌无效", "code": "unauthorized"}), 401
        return None

    return bp


def new_id(table: str) -> int:
    return db.execute(f"INSERT INTO {table} DEFAULT VALUES")  # 仅用于占位，正常不会调用

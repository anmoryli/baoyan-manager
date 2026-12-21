"""统一智能体入口。对话和工具审批都只对当前账号开放。"""
import json

from flask import request

from .common import body, handle_errors, make_blueprint, ok
from ..services import assistant_runtime as runtime, assistant_tools, growth

bp = make_blueprint("assistant", "/api/assistant")


@bp.get("")
@handle_errors
def index():
    user = growth.owner()
    thread = request.args.get("thread")
    rows = runtime.history(user, thread)
    if thread:
        for row in rows:
            row["trace"] = json.loads(row["trace"])
    return ok(items=rows, roles={k: v[1] for k, v in assistant_tools.ROLES.items() if k != "成长助手"})


@bp.post("/preview")
@handle_errors
def preview():
    return ok(preview=runtime.prepare(growth.owner(), body()))


@bp.post("/runs")
@handle_errors
def start():
    return ok(runtime.start(growth.owner(), body()))


@bp.get("/runs/<key>")
@handle_errors
def detail(key):
    return ok(runtime.detail(growth.owner(), key))


@bp.post("/runs/<key>")
@handle_errors
def control(key):
    runtime.control(growth.owner(), key, body())
    return ok()

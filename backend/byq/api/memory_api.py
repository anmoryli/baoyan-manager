"""记忆管理只使用当前登录账号。"""
from flask import request

from .common import body, handle_errors, make_blueprint, ok
from ..services import growth, memory

bp = make_blueprint("memory", "/api/memory")


@bp.get("")
@handle_errors
def listing():
    return ok(items=memory.search(growth.owner(), request.args.get("q", ""),
                                  status=request.args.get("status", "active"),
                                  as_of=request.args.get("asOf"), usage="status" in request.args))


@bp.get("/metrics")
@handle_errors
def metrics():
    return ok(metrics=memory.metrics(growth.owner()))


@bp.post("")
@handle_errors
def create():
    data = body()
    if data.get("confirmed") is not True:
        raise ValueError("请先核对内容并确认保存为长期记忆")
    return ok(item=memory.remember(growth.owner(), data.get("title"), data.get("content"),
                                   data.get("source", "手动添加")))


@bp.patch("/<int:key>")
@handle_errors
def edit(key):
    return ok(item=memory.update(growth.owner(), key, body()))


@bp.delete("/<int:key>")
@handle_errors
def delete(key):
    memory.remove(growth.owner(), key, body().get("revision"))
    return ok()

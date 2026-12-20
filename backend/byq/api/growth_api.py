"""学期计划、课程、政策、经历与成果共用的本机接口。"""
from flask import request

from ..services import growth
from .common import body, handle_errors, make_blueprint, ok

bp = make_blueprint("growth", "/api/growth")


@bp.get("")
@handle_errors
def records():
    return ok(items=growth.list_records(request.args.get("kind")))


@bp.post("")
@handle_errors
def save():
    return ok(items=growth.save_batch(body().get("items")))


@bp.delete("/<int:key>")
@handle_errors
def remove(key):
    growth.remove(key, body().get("revision"))
    return ok()


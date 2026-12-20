"""学期计划、课程、政策、经历与成果共用的本机接口。"""
from flask import request

from ..services import growth, growth_advisor
from .common import body, handle_errors, make_blueprint, ok

bp = make_blueprint("growth", "/api/growth")


@bp.get("/advisor")
@handle_errors
def destination():
    return ok(growth_advisor.preview())


@bp.post("/advisor")
@handle_errors
def advisor():
    return ok(answer=growth_advisor.ask(body()))


@bp.get("")
@handle_errors
def records():
    return ok(items=growth.list_records(request.args.get("kind")))


@bp.post("/undo")
@handle_errors
def undo():
    data = body()
    growth.undo_advice(data.get("report"), data.get("goalId"), data.get("step"))
    return ok()


@bp.post("")
@handle_errors
def save():
    return ok(items=growth.save_batch(body().get("items")))


@bp.delete("/<int:key>")
@handle_errors
def remove(key):
    growth.remove(key, body().get("revision"))
    return ok()


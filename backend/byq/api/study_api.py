"""学业测算只读入本次选中的数据，不修改成绩。"""
from .common import body, handle_errors, make_blueprint, ok
from ..services.study import calculate

bp = make_blueprint("study", "/api/study")


@bp.post("/calculate")
@handle_errors
def preview():
    return ok(calculate(body()))

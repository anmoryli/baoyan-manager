"""配置入口只负责发现、授权和本地预览，执行走 AI 对话的逐次确认。"""
from .common import body, handle_errors, make_blueprint, ok
from ..services import mcp_client as client
from ..services.growth import owner

bp = make_blueprint("mcp", "/api/mcp")


@bp.get("")
@handle_errors
def servers():
    return ok(items=client.servers(owner()))


@bp.post("/discover")
@handle_errors
def discover():
    return ok(item=client.discover(owner(), body()))


@bp.post("/authorize")
@handle_errors
def authorize():
    return ok(item=client.authorize(owner(), body()))


@bp.post("/preview")
@handle_errors
def preview():
    data = body()
    return ok(preview=client.preview(owner(),data.get("name"),data.get("arguments")))


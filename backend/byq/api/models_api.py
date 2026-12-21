"""本机模型管理接口。只返回公开配置和密钥是否已填写。"""
from .common import body, handle_errors, make_blueprint, ok
from ..services import growth, model_profiles

bp = make_blueprint("models", "/api/models")


@bp.get("")
@handle_errors
def models():
    return ok(model_profiles.catalog(growth.owner()))


@bp.post("")
@handle_errors
def save():
    return ok(item=model_profiles.save(growth.owner(), body()))


@bp.post("/select")
@handle_errors
def select():
    model_profiles.select(growth.owner(), body().get("id"))
    return ok()


@bp.delete("/<profile_id>")
@handle_errors
def remove(profile_id):
    model_profiles.remove(growth.owner(), profile_id)
    return ok()


@bp.post("/test")
@handle_errors
def probe():
    return ok(model=model_profiles.probe(growth.owner(), body().get("id", "")))

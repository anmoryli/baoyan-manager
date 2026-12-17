"""数据与隐私：授权、待传字段、同步、删除申请。"""
from __future__ import annotations

from typing import Any

from ..services import devices, sync
from .common import body, handle_errors, make_blueprint, ok

bp = make_blueprint("privacy", "/api")


@bp.get("/privacy/overview")
@handle_errors
def overview():
    return ok(sync.overview())


@bp.put("/privacy/consents")
@handle_errors
def set_consents():
    data = body()
    revoked = False
    for kind in ("profile", "ai_chat"):
        if kind in data:
            was = sync.consents().get(kind)
            sync.set_consent(kind, bool(data[kind]))
            if was and not data[kind]:
                revoked = True
    if data.get("profile"):
        sync.enqueue_profile_and_apps()
    if data.get("ai_chat"):
        sync.process_pending_ai_messages()
    result = sync.overview()
    if revoked and result["config"]["server_url"]:
        # 关闭授权后，把“未授权”同步给后台，由后台删除已同步的对应数据
        r = sync.sync_now(force=True)
        result["revoke_sync"] = r
        result = sync.overview()
        result["revoke_sync"] = r
    return ok(result)


@bp.put("/privacy/config")
@handle_errors
def set_config():
    return ok({"config": sync.set_config(body())})


@bp.post("/privacy/sync-now")
@handle_errors
def sync_now():
    sync.enqueue_profile_and_apps()
    return ok(sync.sync_now())


@bp.delete("/privacy/queue")
@handle_errors
def clear_queue():
    return ok(sync.clear_pending())


@bp.post("/privacy/delete-request")
@handle_errors
def delete_request():
    return ok(sync.request_delete())


@bp.post("/privacy/refresh-queue")
@handle_errors
def refresh_queue():
    return ok(sync.enqueue_profile_and_apps())


def _unused() -> Any:
    return sync


@bp.post("/privacy/activate")
@handle_errors
def activate():
    sync.activate(body())
    return ok()


@bp.post("/privacy/email/send")
@handle_errors
def send_email_code():
    sync.email_auth(body(), "send")
    return ok()


@bp.post("/privacy/email/login")
@handle_errors
def email_login():
    sync.email_auth(body(), "login")
    return ok()


@bp.get("/devices/status")
@handle_errors
def device_status():
    return ok(devices.update())


@bp.post("/devices/bind")
@handle_errors
def bind_device():
    return ok(devices.update("bind"))


@bp.post("/devices/unbind")
@handle_errors
def unbind_device():
    return ok(devices.update("unbind", body().get("device_id")))

"""日程与邮件提醒。"""
from __future__ import annotations

import time
from typing import Any

from flask import request

from .. import db
from ..services import reminders, schedule
from .common import body, handle_errors, make_blueprint, ok, query_bool

bp = make_blueprint("schedule", "/api")


@bp.get("/events")
@handle_errors
def list_events():
    f = {
        "from": request.args.get("from", ""),
        "to": request.args.get("to", ""),
        "application_id": request.args.get("application_id") or None,
        "include_done": query_bool("include_done"),
    }
    return ok({"items": schedule.list_events(f), "kinds": schedule.KINDS})


@bp.post("/events")
@handle_errors
def create_event():
    return ok({"event": schedule.create_event(body())})


@bp.patch("/events/<int:event_id>")
@handle_errors
def patch_event(event_id: int):
    return ok({"event": schedule.update_event(event_id, body())})


@bp.delete("/events/<int:event_id>")
@handle_errors
def remove_event(event_id: int):
    schedule.delete_event(event_id)
    return ok()


@bp.get("/events/month")
@handle_errors
def month():
    now = time.localtime()
    year = int(request.args.get("year") or now.tm_year)
    month_ = int(request.args.get("month") or now.tm_mon)
    return ok(schedule.month_view(year, month_))


@bp.get("/events/upcoming")
@handle_errors
def upcoming():
    return ok({"items": schedule.upcoming(int(request.args.get("limit") or 12))})


# ---------------------------------------------------------------- 提醒


@bp.get("/reminders/status")
@handle_errors
def status():
    return ok(reminders.status())


@bp.post("/reminders/service")
@handle_errors
def service():
    return ok(reminders.set_service_state(body().get("state", "running")))


@bp.get("/mail-settings")
@handle_errors
def get_mail():
    return ok({"settings": reminders.get_mail_settings()})


@bp.put("/mail-settings")
@handle_errors
def put_mail():
    return ok({"settings": reminders.update_mail_settings(body())})


@bp.post("/reminders/test")
@handle_errors
def test_mail():
    return ok(reminders.send_test())


@bp.get("/reminder-logs")
@handle_errors
def logs():
    return ok({"items": reminders.logs(int(request.args.get("limit") or 100))})


@bp.post("/reminder-logs/<int:log_id>/retry")
@handle_errors
def retry(log_id: int):
    return ok(reminders.retry(log_id))


@bp.get("/reminders/missed")
@handle_errors
def missed():
    return ok({"items": reminders.missed()})


@bp.post("/reminders/missed/send")
@handle_errors
def send_missed():
    data = body()
    lid = data.get("log_id")
    return ok(reminders.send_missed(int(lid) if lid else None))


@bp.post("/reminders/missed/<int:log_id>/dismiss")
@handle_errors
def dismiss(log_id: int):
    reminders.dismiss_missed(log_id)
    return ok()


@bp.post("/reminders/scan")
@handle_errors
def scan_now():
    return ok(reminders.scan())


def _unused() -> Any:
    return db

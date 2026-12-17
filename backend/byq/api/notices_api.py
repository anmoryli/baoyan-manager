"""保研通知：检索、详情、收藏、数据源、刷新、改期影响。"""
from __future__ import annotations

import threading
import uuid
from typing import Any

from flask import request

from .. import db
from ..services import applications as app_svc
from ..services import desktop_notices, notices as svc
from ..services import schedule
from .common import ApiError, body, handle_errors, make_blueprint, ok, query_bool

bp = make_blueprint("notices", "/api")

_refresh_lock = threading.Lock()


@bp.get("/notices/meta")
@handle_errors
def meta():
    regions = [r["region"] for r in db.q("SELECT DISTINCT region FROM notices WHERE region<>'' ORDER BY region")]
    schools = [r["school"] for r in db.q("SELECT DISTINCT school FROM notices WHERE school<>'' ORDER BY school")]
    years = [r["year"] for r in db.q("SELECT DISTINCT year FROM notices WHERE year IS NOT NULL ORDER BY year DESC")]
    return ok(
        {
            "national": desktop_notices.progress(),
            "regions": regions,
            "schools": schools,
            "years": years,
            "stages": ["夏令营", "预推免", "正式填报", "复试", "待录取确认", "其他"],
            "categories": ["夏令营", "预推免", "复试", "待录取", "招生简章", "通知公告"],
            "statuses": ["报名中", "未开始", "已截止", "未注明"],
            "disciplines": svc.DISCIPLINES,
            "last_refresh": db.get_setting("notices_last_refresh", "") or "",
        }
    )


@bp.get("/notices")
@handle_errors
def list_notices():
    f = {
        "q": request.args.get("q", ""),
        "region": request.args.get("region", ""),
        "school": request.args.get("school", ""),
        "discipline": request.args.get("discipline", ""),
        "stage": request.args.get("stage", ""),
        "category": request.args.get("category", ""),
        "year": request.args.get("year", ""),
        "status": request.args.get("status", ""),
        "soon": request.args.get("soon", ""),
        "favorite": query_bool("favorite"),
        "changed": query_bool("changed"),
        "include_aggregator": query_bool("include_aggregator"),
        "relevant_only": query_bool("relevant", True),
        "page": request.args.get("page", 1),
        "per_page": request.args.get("per_page", 30),
    }
    res = svc.search(f)
    light = []
    for n in res["items"]:
        light.append({k: v for k, v in n.items() if k != "raw_text"})
    return ok({"items": light, "total": res["total"], "page": res["page"], "per_page": res["per_page"]})


@bp.get("/notices/changes")
@handle_errors
def changes():
    items = svc.changes_overview()
    for it in items:
        for r in it.get("revisions") or []:
            r["changes"] = db.jloads(r.get("changes"), {})
    return ok({"items": items})


@bp.get("/notices/<int:notice_id>")
@handle_errors
def notice_detail(notice_id: int):
    row = db.q1("SELECT * FROM notices WHERE id=?", (notice_id,))
    if not row:
        raise LookupError("通知不存在")
    n = svc.notice_dict(row)
    n["apply_status"] = svc.apply_status(n)
    n["revisions"] = db.q("SELECT * FROM notice_revisions WHERE notice_id=? ORDER BY id DESC LIMIT 10", (notice_id,))
    for r in n["revisions"]:
        r["changes"] = db.jloads(r.get("changes"), {})
    imp = svc.impacted(notice_id)
    n["impact"] = {"applications": imp["applications"], "events": imp["events"]}
    if n.get("supersedes_id"):
        old = db.q1("SELECT id, title, apply_end, url FROM notices WHERE id=?", (n["supersedes_id"],))
        n["supersedes"] = old
    if n.get("duplicate_of"):
        dup = db.q1("SELECT id, title, url FROM notices WHERE id=?", (n["duplicate_of"],))
        n["duplicate"] = dup
    n["linked_applications"] = db.q("SELECT id, batch, status FROM applications WHERE notice_id=?", (notice_id,))
    return ok({"notice": n})


@bp.post("/notices/<int:notice_id>/favorite")
@handle_errors
def favorite(notice_id: int):
    data = body()
    row = db.q1("SELECT id, favorite FROM notices WHERE id=?", (notice_id,))
    if not row:
        raise LookupError("通知不存在")
    value = int(data.get("value", not row["favorite"]))
    db.execute("UPDATE notices SET favorite=? WHERE id=?", (value, notice_id))
    return ok({"favorite": bool(value)})


@bp.post("/notices/<int:notice_id>/create-application")
@handle_errors
def create_application(notice_id: int):
    data = body()
    app = app_svc.create_from_notice(notice_id, data.get("batch"), data.get("year"))
    return ok({"application": app})


@bp.post("/notices/<int:notice_id>/events")
@handle_errors
def add_events(notice_id: int):
    data = body()
    kinds = data.get("kinds") or ["报名开始", "报名截止"]
    events = schedule.events_from_notice(notice_id, kinds)
    if not events:
        raise ApiError("该通知没有可用的报名起止日期，无法生成节点", 400, "no_dates")
    return ok({"events": events})


@bp.post("/notices/<int:notice_id>/apply-change")
@handle_errors
def apply_change(notice_id: int):
    return ok(svc.apply_change(notice_id))


# ---------------------------------------------------------------- 数据源


@bp.get("/sources")
@handle_errors
def list_sources():
    rows = db.q("SELECT * FROM sources ORDER BY kind, school, college, name")
    out = []
    for r in rows:
        s = svc.source_dict(r)
        s["notice_count"] = db.q1("SELECT COUNT(*) AS n FROM notices WHERE source_id=?", (r["id"],))["n"]
        s["config"] = {k: v for k, v in (s.get("config") or {}).items() if k in ("item_selector", "title_selector", "link_selector", "date_selector", "detail_selector", "date_format", "max_pages")}
        out.append(s)
    job = db.get_setting("refresh_job", {}) or {}
    return ok({"items": out, "refresh_job": job, "last_refresh": db.get_setting("notices_last_refresh", "") or ""})


@bp.post("/sources")
@handle_errors
def add_source():
    data = body()
    for f in ("id", "name", "list_url"):
        if not str(data.get(f, "")).strip():
            raise ValueError(f"缺少必填字段：{f}")
    sid = str(data["id"]).strip()
    if db.q1("SELECT id FROM sources WHERE id=?", (sid,)):
        raise ApiError("数据源编号已存在", 409, "duplicate")
    cfg = {k: v for k, v in data.items() if k not in ("id", "name", "school", "college", "kind", "region", "tags", "disciplines", "list_url")}
    db.execute(
        """INSERT INTO sources(id, name, school, college, kind, region, tags, disciplines, list_url, config, is_builtin, enabled)
           VALUES(?,?,?,?,?,?,?,?,?,?,0,1)""",
        (
            sid, data["name"], data.get("school", ""), data.get("college", ""), data.get("kind", "grad_school"), data.get("region", ""),
            db.jdumps(data.get("tags") or []), db.jdumps(data.get("disciplines") or []), data["list_url"], db.jdumps(cfg),
        ),
    )
    return ok({"id": sid})


@bp.patch("/sources/<source_id>")
@handle_errors
def patch_source(source_id: str):
    row = db.q1("SELECT * FROM sources WHERE id=?", (source_id,))
    if not row:
        raise LookupError("数据源不存在")
    data = body()
    sets, params = [], []
    for f in ("name", "school", "college", "kind", "region", "list_url", "enabled"):
        if f in data:
            sets.append(f"{f}=?")
            params.append(int(data[f]) if f == "enabled" else data[f])
    cfg = data.get("config")
    top = {k: v for k, v in data.items() if k not in ("id", "name", "school", "college", "kind", "region", "list_url", "enabled", "config", "tags", "disciplines")}
    if cfg or top:
        sets.append("config=?")
        params.append(db.jdumps(cfg if isinstance(cfg, dict) else top))
    if sets:
        params.append(source_id)
        db.execute(f"UPDATE sources SET {', '.join(sets)} WHERE id=?", params)
    return ok({"source": svc.get_source(source_id)})


@bp.delete("/sources/<source_id>")
@handle_errors
def remove_source(source_id: str):
    row = db.q1("SELECT is_builtin FROM sources WHERE id=?", (source_id,))
    if not row:
        raise LookupError("数据源不存在")
    if row["is_builtin"]:
        raise ApiError("内置数据源不能删除，可以停用", 409, "builtin")
    db.execute("UPDATE notices SET source_id=NULL WHERE source_id=?", (source_id,))
    db.execute("DELETE FROM sources WHERE id=?", (source_id,))
    return ok()


def _refresh_job(source_ids: list[str] | None, max_details: int) -> None:
    try:
        result = svc.refresh_desktop(only_enabled=not source_ids, source_ids=source_ids, max_details=max_details)
        result["status"] = "done"
    except Exception as e:  # noqa: BLE001
        result = {"status": "error", "error": f"{type(e).__name__}: {e}", "finished_at": db.now_iso()}
    db.set_setting("refresh_job", result)


@bp.post("/sources/refresh")
@handle_errors
def refresh_sources():
    data = body()
    ids = data.get("source_ids") or None
    job = db.get_setting("refresh_job", {}) or {}
    if job.get("status") == "running":
        raise ApiError("已有刷新任务在进行中", 409, "running")
    job = {"status": "running", "started_at": db.now_iso(), "source_ids": ids}
    db.set_setting("refresh_job", job)
    t = threading.Thread(target=_refresh_job, args=(ids, int(data.get("max_details") or 12)), name="byq-refresh", daemon=True)
    t.start()
    return ok({"job": job})


@bp.get("/sources/refresh/status")
@handle_errors
def refresh_status():
    return ok({"job": db.get_setting("refresh_job", {}) or {}, "last_refresh": db.get_setting("notices_last_refresh", "") or ""})


def _unused() -> Any:
    return uuid

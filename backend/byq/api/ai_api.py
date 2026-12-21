"""全流程 AI 助手：运行、SSE 事件流、取消、重试、建议。"""
from __future__ import annotations

import json
import time
from typing import Any, Iterator

from flask import Response, request, stream_with_context

from .. import db
from ..services import agent, applications as app_svc, llm, sync
from .common import ApiError, body, handle_errors, make_blueprint, ok

bp = make_blueprint("ai", "/api")


@bp.get("/ai/config")
@handle_errors
def get_config():
    return ok(llm.status())


@bp.put("/ai/config")
@handle_errors
def put_config():
    return ok(llm.save_runtime_config(body()))


@bp.get("/ai/status")
@handle_errors
def status():
    return ok({"ai": llm.status(), "active_run_id": agent.active_run_id()})


@bp.post("/ai/runs")
@handle_errors
def create_run():
    data = body()
    kind = data.get("kind") or "问答"
    if kind not in ("定位", "问答"):
        raise ValueError("kind 必须是 定位 或 问答")
    question = (data.get("question") or "").strip()
    if kind == "定位" and not question:
        question = "请根据我的档案和本地通知，给出院校定位建议。"
    if not question:
        raise ValueError("请输入问题")
    try:
        return ok(agent.start_run(kind, question, data.get("parent_run_id"), snapshot=llm.ensure_ready(),
                                  context=data.get("context")))
    except llm.NotConfigured as e:
        raise ApiError(str(e), 503, "ai_not_configured")
    except RuntimeError as e:
        raise ApiError(str(e), 409, "busy")


@bp.get("/ai/runs")
@handle_errors
def list_runs():
    limit = min(100, max(1, request.args.get("limit", 30, type=int)))
    page = max(1, request.args.get("page", 1, type=int))
    total = db.q1("SELECT COUNT(*) AS n FROM ai_runs")["n"]
    return ok({"items": agent.history(limit, (page - 1) * limit), "total": total})


@bp.get("/ai/runs/<run_id>")
@handle_errors
def run_detail(run_id: str):
    return ok(agent.run_detail(run_id, int(request.args.get("after") or 0)))


@bp.get("/ai/runs/<run_id>/stream")
def stream(run_id: str):
    """SSE：按序号推送事件；after / Last-Event-ID 支持断线重连，不重复。"""
    run = db.q1("SELECT id FROM ai_runs WHERE id=?", (run_id,))
    if not run:
        return {"ok": False, "error": "运行记录不存在"}, 404
    try:
        after = max([0] + [int(v) for v in (request.args.get("after"), request.headers.get("Last-Event-ID")) if v and v.isdecimal() and len(v) < 19])
    except Exception:
        after = 0

    def gen() -> Iterator[str]:
        last = after
        idle = 0
        while True:
            rows = db.q("SELECT seq, type, data FROM ai_events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 300", (run_id, last))
            for r in rows:
                last = r["seq"]
                try:
                    payload = json.loads(r["data"])
                except Exception:
                    payload = {}
                payload.setdefault("run_id", run_id)
                payload["seq"] = r["seq"]
                yield f"id: {r['seq']}\nevent: {r['type']}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if r["type"] == "run_done":
                    return
            idle += 1
            if idle % 150 == 0:
                yield ": keepalive\n\n"
            if not rows:
                # 运行已结束且没有新事件：结束流（客户端收到 run_done 后会主动关闭）
                st = db.q1("SELECT status FROM ai_runs WHERE id=?", (run_id,))
                if st and st["status"] != "running":
                    return
            time.sleep(0.08)

    return Response(
        stream_with_context(gen()),
        mimetype="text/event-stream",
        # 注意：不能设置 Connection 等逐跳头（PEP 3333 禁止），连接管理交给服务器
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@bp.post("/ai/runs/<run_id>/cancel")
@handle_errors
def cancel(run_id: str):
    return ok(agent.cancel_run(run_id))


@bp.post("/ai/runs/<run_id>/retry")
@handle_errors
def retry(run_id: str):
    run = db.q1("SELECT * FROM ai_runs WHERE id=?", (run_id,))
    if not run:
        raise LookupError("运行记录不存在")
    try:
        return ok(agent.start_run(run["kind"], run["question"], parent_run_id=run_id, snapshot=llm.ensure_ready(),
                                  context=db.jloads(run.get("context"), {})))
    except llm.NotConfigured as e:
        raise ApiError(str(e), 503, "ai_not_configured")
    except RuntimeError as e:
        raise ApiError(str(e), 409, "busy")


@bp.get("/ai/recommendations")
@handle_errors
def recommendations():
    return ok({"items": agent.recommendations(request.args.get("run_id") or None)})


@bp.post("/ai/recommendations/<int:rec_id>/create-application")
@handle_errors
def create_application(rec_id: int):
    rec = db.q1("SELECT * FROM ai_recommendations WHERE id=?", (rec_id,))
    if not rec:
        raise LookupError("建议不存在")
    if rec.get("application_id"):
        return ok({"application": app_svc.get_application(rec["application_id"]), "already": True})
    if rec.get("notice_id"):
        app = app_svc.create_from_notice(int(rec["notice_id"]), rec.get("batch") or None, rec.get("year") or None)
    else:
        if not rec.get("school"):
            raise ValueError("该建议没有学校信息，无法建立申请")
        app = app_svc.create_application(
            {
                "school_name": rec["school"],
                "college_name": rec.get("college") or "（待确认学院）",
                "program_name": rec.get("program") or "（待确认方向）",
                "batch": rec.get("batch") or "其他",
                "year": rec.get("year"),
                "notes": "来自 AI 定位建议（待核实）：请到官网核对招生简章后完善。",
            }
        )
    db.execute("UPDATE ai_recommendations SET application_id=? WHERE id=?", (app["id"], rec_id))
    return ok({"application": app})


@bp.post("/ai/messages/<int:msg_id>/share")
@handle_errors
def share_message(msg_id: int):
    return ok(sync.enqueue_ai_message(msg_id))


def _unused() -> Any:
    return sync

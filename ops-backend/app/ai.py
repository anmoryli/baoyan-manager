"""后台配置与桌面端推理共用同一份发布历史。"""

import json
import re
import time
import uuid

from flask import (
    Blueprint,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    stream_with_context,
    url_for,
)

from . import ai_provider as provider
from .admin.security import login_required, verify_csrf
from .api.auth import require_user
from .db import get_db, transaction
from .timeutil import utc_now_iso

bp = Blueprint("ai", __name__)


@bp.before_request
def identify():
    g.rid = uuid.uuid4().hex
    if request.path.startswith("/api/"):
        g.viewer = require_user()["user_id"]


@bp.after_request
def identify_response(response):
    response.headers["X-Request-ID"] = g.rid
    return response


def current():
    return get_db().execute("""SELECT v.*,m.* FROM ai_versions v LEFT JOIN ai_models m
        ON m.id=v.model_id ORDER BY revision DESC LIMIT 1""").fetchone() or {
        "revision": 0,
        "id": None,
    }


def model(key):
    return get_db().execute(
        "SELECT * FROM ai_models WHERE id=?", (key,)
    ).fetchone() or abort(404)


def check_revision():
    if request.form.get("expected_revision", type=int) != current()["revision"]:
        abort(409, "当前发布版本已变化，请刷新页面。")


@bp.get("/admin/models")
@login_required
def models():
    db = get_db()
    rows = db.execute("""SELECT m.*, (SELECT count(*) FROM ai_calls WHERE model_id=m.id) calls
                        FROM ai_models m ORDER BY id DESC""")
    history = db.execute("SELECT * FROM ai_versions ORDER BY revision DESC")
    return render_template("models.html", rows=rows, history=history, active=current())


@bp.post("/admin/models")
@bp.post("/admin/models/<int:key>/<action>")
@login_required
def manage(key=None, action="save"):
    verify_csrf()
    check_revision()
    db = get_db()
    form = request.form
    parent = key or form.get("parent", type=int)
    row = model(parent) if parent else {}
    if action in ("save", "rotate-key"):
        data = row if action == "rotate-key" else form
        name, label, mode = (data[k].strip() for k in ("model", "display_name", "mode"))
        token = form.get("token", "").strip()
        if (
            not re.fullmatch(r"[\w./-]{1,150}", name)
            or not 1 <= len(label) <= 60
            or mode not in ("json_local", "native")
            or ("hunyuan" in name.lower() and mode != "json_local")
        ):
            abort(422, "检查模型标识、名称和调用模式。")
        if token:
            if not re.fullmatch(r"[!-~]{8,512}", token):
                abort(422, "密钥格式有误。")
            try:
                secret, suffix = provider.cipher().encrypt(token.encode()), token[-4:]
            except provider.Failure as exc:
                abort(503, exc.label)
        elif row and action == "save":
            secret, suffix = row["secret"], row["suffix"]
        else:
            abort(422, "请填写供应商密钥。")
        with transaction():
            check_revision()
            key = db.execute(
                """INSERT INTO ai_models(model,display_name,mode,secret,suffix)
                                VALUES (?,?,?,?,?)""",
                (name, label, mode, secret, suffix),
            ).lastrowid
    elif action in ("test", "publish", "rollback", "disable"):
        if action == "disable":
            if current()["id"] != key:
                abort(409)
            key = None
        else:
            if (
                action == "rollback"
                and not db.execute(
                    "SELECT 1 FROM ai_versions WHERE model_id=?", (key,)
                ).fetchone()
            ):
                abort(422)
            if action != "test" and not row["tested"]:
                abort(422, "请先测试模型。")
            # 网络请求放在事务外，慢响应不会阻塞其他管理员写入。
            start = time.monotonic()
            try:
                with provider.send(
                    row,
                    dict(
                        model=row["model"],
                        stream=True,
                        max_tokens=12,
                        messages=[dict(role="user", content="请回复 OK")],
                    ),
                ) as response:
                    if len(list(provider.frames(response))) < 2:
                        raise provider.Failure()
            except provider.ERRORS as exc:
                reason = getattr(exc, "label", "流式测试失败")
                db.execute(
                    "UPDATE ai_models SET tested=0,error=? WHERE id=?", (reason, key)
                )
                abort(422, reason)
            db.execute(
                "UPDATE ai_models SET tested=1,latency=?,error='' WHERE id=?",
                (round((time.monotonic() - start) * 1000), key),
            )
        if action != "test":
            with transaction():
                check_revision()
                db.execute(
                    "INSERT INTO ai_versions(model_id,updated,actor) VALUES(?,?,?)",
                    (key, utc_now_iso(), session["admin_user"]),
                )
    else:
        abort(404)
    return redirect(url_for("ai.models", _anchor=f"model-{key}"))


@bp.get("/api/v1/ai/config")
def config():
    row = current()
    data = dict(revision=row["revision"], enabled=bool(row["id"]))
    if row["id"]:
        data.update(
            model=row["model"],
            display_name=row["display_name"],
            mode=row["mode"],
            stream=True,
            chat_path="/api/v1/ai/chat/completions",
            max_output_tokens=4096,
            updated_at=row["updated"],
        )
    else:
        data.update(status="未启用")
    result = jsonify(data)
    result.set_etag(f"ai-{row['revision']}")
    result.headers["Cache-Control"] = "private, no-cache"
    return result.make_conditional(request)


def problem(status, code, **extra):
    result = jsonify(
        error=code,
        message="AI 服务暂不可用，请稍后重试" if status >= 500 else code,
        retryable=status >= 500 or status == 429,
        request_id=g.rid,
        **extra,
    )
    result.status_code = status
    return result


@bp.post("/api/v1/ai/chat/completions")
def chat():
    body = request.get_json(silent=True)
    try:
        nonce = str(uuid.UUID(request.headers.get("Idempotency-Key", "")))
    except ValueError:
        return problem(400, "invalid_key")
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("messages"), list)
        or not body["messages"]
    ):
        return problem(422, "invalid_messages")
    size = body.get("max_tokens", body.get("max_completion_tokens", 4096))
    if (
        type(size) != int
        or not 1 <= size <= 4096
        or type(body.get("stream", False)) != bool
    ):
        return problem(422, "invalid_parameters")
    # 同一事务完成修订核对、并发限制和去重，跨 worker 生效。
    user, now = g.viewer, int(time.time())
    with transaction() as db:
        row = current()
        if not row["id"]:
            return problem(503, "model_unavailable")
        if request.headers.get("X-Config-Revision") != str(row["revision"]):
            return problem(409, "config_changed", current_revision=row["revision"])
        if body.get("model", row["model"]) != row["model"]:
            return problem(422, "invalid_model")
        if db.execute(
            "SELECT 1 FROM ai_calls WHERE user_id=? AND nonce=?", (user, nonce)
        ).fetchone():
            return problem(409, "duplicate_request")
        db.execute("DELETE FROM ai_calls WHERE started<?", (now - 86400,))
        total, pending = db.execute(
            """SELECT count(*),count(*) FILTER(WHERE done=0 AND started>?)
            FROM ai_calls WHERE user_id=?""",
            (now - 300, user),
        ).fetchone()
        if total >= 500 or pending >= 3:
            result = problem(429, "rate_limit")
            result.headers["Retry-After"] = "60"
            return result
        db.execute(
            "INSERT INTO ai_calls VALUES (?,?,?,?,0)", (user, nonce, row["id"], now)
        )

    def finish(error=""):
        # 流结束时原请求连接已释放，从当前上下文重新取连接。
        db = get_db()
        db.execute(
            "UPDATE ai_calls SET done=1 WHERE user_id=? AND nonce=?", (user, nonce)
        )
        if error:
            db.execute("UPDATE ai_models SET error=? WHERE id=?", (error, row["id"]))

    payload = dict(
        model=row["model"],
        messages=body["messages"],
        max_tokens=size,
        stream=body.get("stream", False),
    )
    fields = ["temperature", "top_p", "stop", "stream_options"]
    if row["mode"] == "native":
        fields.extend(["tools", "tool_choice", "parallel_tool_calls"])
    payload.update({k: body[k] for k in fields if k in body})
    try:
        upstream = provider.send(row, payload)
        if not payload["stream"]:
            with upstream as response:
                data = json.load(response)
                if (
                    not isinstance(data, dict)
                    or "error" in data
                    or not isinstance(data.get("choices"), list)
                ):
                    raise provider.Failure()
                finish()
                return jsonify(data)
    except provider.ERRORS as exc:
        finish(getattr(exc, "label", "供应商异常"))
        status = getattr(exc, "status", 502)
        result = problem(
            status,
            {503: "model_unavailable", 429: "rate_limit", 504: "timeout"}.get(
                status, "upstream_error"
            ),
        )
        if status == 429:
            result.headers["Retry-After"] = str(exc.retry)
        return result

    @stream_with_context
    def generate():
        error = ""
        try:
            yield from provider.frames(upstream)
        except provider.ERRORS:
            error = "回答中断"
            yield (
                "data: "
                + json.dumps(
                    dict(
                        error=dict(
                            code="upstream_interrupted", message=error, request_id=g.rid
                        )
                    )
                )
                + "\n\n"
            )
        finally:
            upstream.close()
            finish(error)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )

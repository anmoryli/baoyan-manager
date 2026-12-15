"""Server-rendered admin UI (``/admin/...``)."""

from __future__ import annotations

import json
import secrets
from collections import Counter
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from ..config import API_VERSION
from ..db import get_db
from ..netutil import client_ip
from ..timeutil import to_beijing, utc_now_iso
from . import queries
from .security import (
    ADMIN_SESSION_KEY,
    CSRF_SESSION_KEY,
    current_target,
    get_csrf_token,
    is_safe_next_url,
    login_required,
    verify_csrf,
)

bp = Blueprint(
    "admin",
    __name__,
    url_prefix="/admin",
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)

PER_PAGE = 50
CONSENT_FILTERS = {"all": "全部", "profile": "已授权资料", "ai_chat": "已授权 AI 问答", "any": "任一授权", "none": "未授权"}
DELETE_FILTERS = {"all": "全部", "yes": "已申请删除", "no": "未申请删除"}
SYNC_FILTERS = {"all": "全部", "ok": "成功", "error": "失败", "never": "从未同步"}
LOG_RESULT_FILTERS = {"all": "全部", "ok": "成功", "error": "失败", "delete_requested": "已申请删除"}

# Used to keep the response time of a failed login similar to a successful one.
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(16))


@bp.app_context_processor
def _inject_globals() -> dict:
    return {
        "csrf_token": get_csrf_token,
        "api_version": API_VERSION,
        "sync_result_label": _sync_result_label,
        "redaction_label": _redaction_label,
    }


@bp.app_template_filter("beijing")
def _beijing_filter(value: str | None) -> str:
    return to_beijing(value)


@bp.app_template_filter("from_json")
def _from_json_filter(value: str | None) -> list:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _sync_result_label(result: str | None) -> str:
    return {
        "ok": "成功",
        "error": "失败",
        "delete_requested": "成功",
    }.get(result or "", "从未")


def _redaction_label(redaction: str | None) -> str:
    return {
        "none": "未做额外脱敏",
        "quoted_material_removed": "已移除引用材料",
    }.get(redaction or "", redaction or "—")


def _page_arg() -> int:
    try:
        return max(1, int(request.args.get("page", "1")))
    except ValueError:
        return 1


def _choice_arg(name: str, allowed: dict[str, str]) -> str:
    value = request.args.get(name, "all")
    return value if value in allowed else "all"


@bp.before_request
def _protect_forms() -> None:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        verify_csrf()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get(ADMIN_SESSION_KEY):
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        limiter = current_app.extensions["login_limiter"]
        ip = client_ip()
        blocked, retry_after = limiter.blocked(ip)
        if blocked:
            return (
                render_template("login.html", error="登录失败次数过多，请稍后再试。", retry_after=retry_after),
                429,
            )

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        db = get_db()
        row = db.execute(
            "SELECT id, password_hash FROM admin_users WHERE username = ?", (username,)
        ).fetchone()
        if row is None:
            check_password_hash(_DUMMY_PASSWORD_HASH, password)
            limiter.record_failure(ip)
            return render_template("login.html", error="用户名或密码错误。"), 401
        if not check_password_hash(row["password_hash"], password):
            limiter.record_failure(ip)
            return render_template("login.html", error="用户名或密码错误。"), 401

        limiter.reset(ip)
        session.clear()
        session[ADMIN_SESSION_KEY] = username
        session[CSRF_SESSION_KEY] = secrets.token_urlsafe(32)
        session.permanent = True
        db.execute("UPDATE admin_users SET last_login_at = ? WHERE id = ?", (utc_now_iso(), row["id"]))

        next_url = request.form.get("next") or request.args.get("next")
        return redirect(next_url if is_safe_next_url(next_url) else url_for("admin.dashboard"))

    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("admin.login"))


@bp.get("/")
@login_required
def dashboard():
    db = get_db()
    return render_template(
        "dashboard.html",
        stats=queries.dashboard_stats(db),
        recent_logs=queries.list_sync_logs(db, result="all", user_id="", page=1, per_page=6)[0],
        result_labels=LOG_RESULT_FILTERS,
        top_schools=queries.top_schools(db),
        status_distribution=queries.status_distribution(db),
    )


NOTICE_STATES = {
    "all": "全部学校", "ok": "官网全部正常", "partial": "官网部分正常",
    "pending": "官网待核查", "indirect": "仅有间接来源", "missing": "未覆盖",
}


def _coverage_state(row: dict) -> str:
    # 入口运行情况和通知数量分开统计，旧公告不会让故障中的官网显示为正常。
    if row["direct"]:
        if not row["ok"]:
            return "pending"
        return "ok" if row["ok"] == row["direct"] else "partial"
    return "indirect" if row["national"] or row["aggregated"] else "missing"


@bp.get("/notices")
@login_required
def notices():
    path = Path(current_app.config["OPS_DB_PATH"]).parent / "collector" / "coverage.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return render_template("notices.html", message="等待采集服务生成第一份报告。")
    except (OSError, ValueError):
        current_app.logger.exception("无法读取学校采集报告")
        return render_template("notices.html", message="报告读取失败，请检查采集服务日志。"), 503

    q = request.args.get("q", "").strip()[:100]
    status = _choice_arg("status", NOTICE_STATES)
    rows = report["schools"]
    for row in rows:
        row["state"] = _coverage_state(row)
    counts = Counter(row["state"] for row in rows)
    counts["all"] = len(rows)
    matches = [
        row for row in rows
        if (status == "all" or row["state"] == status)
        and (q in row["school"] or q in row["region"] or q in str(row["code"]))
    ]
    total_pages = max(1, (len(matches) + PER_PAGE - 1) // PER_PAGE)
    page = min(_page_arg(), total_pages)
    errors = [s for s in report["sources"] if s["last_status"] == "error"]
    return render_template(
        "notices.html", updated_at=report["updated_at"], errors=errors, counts=counts,
        states=NOTICE_STATES, filters={"q": q, "status": status},
        schools=matches[(page - 1) * PER_PAGE:page * PER_PAGE],
        total=len(matches), total_pages=total_pages, page=page,
    )


@bp.get("/users")
@login_required
def users():
    db = get_db()
    filters = {
        "q": (request.args.get("q") or "").strip(),
        "consent": _choice_arg("consent", CONSENT_FILTERS),
        "delete": _choice_arg("delete", DELETE_FILTERS),
        "sync": _choice_arg("sync", SYNC_FILTERS),
    }
    page = _page_arg()
    rows, total = queries.list_users(db, page=page, per_page=PER_PAGE, **filters)
    return render_template(
        "users.html",
        users=rows,
        filters=filters,
        page=page,
        per_page=PER_PAGE,
        total=total,
        total_pages=max(1, -(-total // PER_PAGE)),
        consent_filters=CONSENT_FILTERS,
        delete_filters=DELETE_FILTERS,
        sync_filters=SYNC_FILTERS,
    )


@bp.get("/users/<user_id>")
@login_required
def user_detail(user_id: str):
    db = get_db()
    user = queries.get_user(db, user_id)
    if user is None:
        abort(404, description="用户不存在或已被清除。")

    ai_messages, ai_total = queries.get_ai_messages(db, user_id)
    sync_logs, sync_log_total = queries.get_user_sync_logs(db, user_id)
    return render_template(
        "user_detail.html",
        user=user,
        profile=queries.get_profile(db, user_id),
        applications=queries.get_applications(db, user_id),
        ai_messages=ai_messages,
        ai_total=ai_total,
        ai_limit=queries.AI_MESSAGE_PAGE_SIZE,
        sync_state=queries.get_sync_state(db, user_id),
        sync_logs=sync_logs,
        sync_log_total=sync_log_total,
        sync_log_limit=queries.USER_SYNC_LOG_LIMIT,
    )


@bp.route("/users/<user_id>/purge", methods=["GET", "POST"])
@login_required
def purge(user_id: str):
    db = get_db()
    user = queries.get_user(db, user_id)
    if user is None:
        abort(404, description="用户不存在或已被清除。")

    if request.method == "POST":
        if request.form.get("confirm") != "yes":
            return (
                render_template(
                    "purge_confirm.html",
                    user=user,
                    error="请先勾选确认框再执行删除。",
                    counts=_purge_preview(db, user_id),
                ),
                400,
            )
        deleted = queries.purge_user(db, user_id)
        flash(f"已永久删除用户 {user_id} 的全部数据（{_purge_summary(deleted)}）。")
        return redirect(url_for("admin.users"))

    return render_template("purge_confirm.html", user=user, counts=_purge_preview(db, user_id))


def _purge_preview(db, user_id: str) -> dict[str, int]:
    counts = {"profiles": 0, "applications": 0, "ai_messages": 0, "sync_state": 0, "sync_logs": 0}
    for table in queries.USER_DATA_TABLES:
        counts[table] = db.execute(
            f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
    return counts


def _purge_summary(deleted: dict[str, int]) -> str:
    labels = {
        "profiles": "资料",
        "applications": "申请",
        "ai_messages": "问答",
        "sync_state": "同步状态",
        "sync_logs": "同步日志",
        "users": "用户记录",
    }
    parts = [f"{label} {deleted.get(key, 0)} 条" for key, label in labels.items()]
    return "、".join(parts)


@bp.get("/sync-logs")
@login_required
def sync_logs():
    db = get_db()
    filters = {
        "result": _choice_arg("result", LOG_RESULT_FILTERS),
        "user_id": (request.args.get("user_id") or "").strip(),
    }
    page = _page_arg()
    rows, total = queries.list_sync_logs(db, page=page, per_page=PER_PAGE, **filters)
    return render_template(
        "sync_logs.html",
        logs=rows,
        filters=filters,
        page=page,
        per_page=PER_PAGE,
        total=total,
        total_pages=max(1, -(-total // PER_PAGE)),
        result_filters=LOG_RESULT_FILTERS,
    )


@bp.app_template_global("current_target")
def _current_target() -> str:
    return current_target()

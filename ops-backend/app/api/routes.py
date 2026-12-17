"""``/api/v1`` — the authenticated sync API used by the desktop client.

Request bodies are never logged.  The only thing written to ``sync_logs`` from
a failed request is a server-generated error code.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from ..config import API_VERSION
from ..db import get_db, transaction
from ..netutil import client_ip, ip_prefix
from ..timeutil import utc_now_iso
from .auth import hash_token, require_user
from .notices import notice_feed
from . import email_login
from .errors import ApiError
from .validation import validate_enroll_payload, validate_sync_payload

bp = Blueprint("api", __name__, url_prefix="/api/v1")
bp.add_url_rule("/notices", view_func=notice_feed, methods=["GET"])

ZERO_ACCEPTED = {"profile": False, "applications": 0, "ai_messages": 0}


def _json_body() -> object:
    limit = current_app.config["MAX_CONTENT_LENGTH"]
    if request.content_length is not None and request.content_length > limit:
        raise ApiError("payload_too_large", 413)
    try:
        payload = request.get_json(force=True, silent=True)
    except RequestEntityTooLarge:
        raise ApiError("payload_too_large", 413) from None
    if payload is None:
        raise ApiError("invalid_json", 400)
    return payload


def _new_user_id(db: sqlite3.Connection) -> str:
    for _ in range(10):
        candidate = "u_" + secrets.token_hex(8)
        if db.execute("SELECT 1 FROM users WHERE user_id = ?", (candidate,)).fetchone() is None:
            return candidate
    raise RuntimeError("无法生成唯一的 user_id")


def _record_sync_log(
    db: sqlite3.Connection,
    user_id: str,
    *,
    app_version: str | None,
    profile: bool,
    applications: int,
    ai_messages: int,
    result: str,
    error: str | None = None,
) -> None:
    db.execute(
        """
        INSERT INTO sync_logs (
            user_id, created_at, app_version,
            profile_count, applications_count, ai_messages_count,
            result, error, ip_prefix
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            utc_now_iso(),
            app_version,
            int(profile),
            applications,
            ai_messages,
            result,
            error,
            ip_prefix(client_ip()),
        ),
    )


def _record_failed_attempt(db: sqlite3.Connection, user: sqlite3.Row, exc: ApiError) -> None:
    """Log a rejected sync.  Only server-generated text goes into the log."""
    label = exc.error
    if exc.error == "invalid_value":
        label = f"invalid_value:{exc.extra.get('field', '')}"
    try:
        with transaction(db):
            _record_sync_log(
                db,
                user["user_id"],
                app_version=None,
                profile=False,
                applications=0,
                ai_messages=0,
                result="error",
                error=label,
            )
            db.execute(
                "UPDATE users SET last_sync_at = ?, last_sync_result = 'error' WHERE id = ?",
                (utc_now_iso(), user["id"]),
            )
    except sqlite3.Error:
        current_app.logger.warning("无法写入同步失败日志 user=%s", user["user_id"])
    else:
        current_app.logger.info("sync rejected user=%s error=%s", user["user_id"], label)


@bp.post("/email/send")
def send_email_code():
    return email_login.send_code(_json_body())


@bp.post("/email/login")
def login_by_email():
    auth = request.headers.get("Authorization", "")
    return email_login.login(_json_body(), auth.removeprefix("Bearer "))


@bp.post("/enroll")
def enroll():
    limiter = current_app.extensions["enroll_limiter"]
    allowed, retry_after = limiter.allow(client_ip())
    if not allowed:
        return jsonify({"error": "rate_limited"}), 429, {"Retry-After": str(retry_after)}

    expected = current_app.config.get("OPS_ENROLL_KEY") or ""
    if not expected:
        current_app.logger.error("BYQ_OPS_ENROLL_KEY 未配置，拒绝注册请求")
        return jsonify({"error": "server_not_configured"}), 503

    data = validate_enroll_payload(_json_body())
    if not hmac.compare_digest(data.enroll_key.encode("utf-8"), expected.encode("utf-8")):
        current_app.logger.warning("enroll rejected: invalid key from %s", ip_prefix(client_ip()))
        raise ApiError("invalid_enroll_key", 401)

    raw_token = secrets.token_hex(32)
    token_hash = hash_token(raw_token)
    now = utc_now_iso()
    db = get_db()

    with transaction(db):
        row = db.execute("SELECT user_id,email_key FROM users WHERE client_id = ?", (data.client_id,)).fetchone()
        if row and row["email_key"]:
            raise ApiError("email_login_required", 403)
        if row is None:
            user_id = _new_user_id(db)
            db.execute(
                """
                INSERT INTO users (
                    client_id, user_id, token_hash, app_version,
                    first_seen_at, last_seen_at, token_rotated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (data.client_id, user_id, token_hash, data.app_version, now, now, now),
            )
        else:
            # Re-enrolling rotates the token and keeps the same user id.
            user_id = row["user_id"]
            db.execute(
                """
                UPDATE users
                   SET token_hash = ?, token_rotated_at = ?, app_version = ?, last_seen_at = ?
                 WHERE client_id = ?
                """,
                (token_hash, now, data.app_version, now, data.client_id),
            )

    current_app.logger.info("enroll ok user=%s rotated=%s", user_id, row is not None)
    return jsonify({"user_id": user_id, "token": raw_token})


@bp.post("/sync")
def sync():
    user = require_user()
    db = get_db()

    try:
        data = validate_sync_payload(_json_body())
        if data.client_id != user["client_id"]:
            raise ApiError("invalid_value", 400, field="client_id")
    except ApiError as exc:
        if exc.status < 500:
            _record_failed_attempt(db, user, exc)
        raise

    now = utc_now_iso()
    user_id = user["user_id"]
    accepted_profile = False
    accepted_applications = 0
    accepted_ai = 0

    with transaction(db):
        current = db.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        if current is None:  # purged between authentication and the write
            raise ApiError("unauthorized", 401)

        if current["delete_requested"]:
            # Storage is stopped: only the attempt itself is logged.
            _record_sync_log(
                db,
                user_id,
                app_version=data.app_version,
                profile=False,
                applications=0,
                ai_messages=0,
                result="delete_requested",
            )
            db.execute(
                "UPDATE users SET last_sync_at = ?, last_sync_result = 'delete_requested' WHERE id = ?",
                (now, user["id"]),
            )
            current_app.logger.info("sync ignored user=%s reason=delete_requested", user_id)
            return jsonify(
                {
                    "ok": True,
                    "accepted": dict(ZERO_ACCEPTED),
                    "server_time": now,
                    "note": "delete_requested",
                }
            )

        # Consent timestamps record when the current state was set.
        for column, at_column, new_value in (
            ("consent_profile", "consent_profile_at", data.consent_profile),
            ("consent_ai_chat", "consent_ai_chat_at", data.consent_ai_chat),
        ):
            if bool(current[column]) != new_value:
                db.execute(
                    f"UPDATE users SET {column} = ?, {at_column} = ? WHERE id = ?",
                    (int(new_value), now, user["id"]),
                )

        # Profile category: profile + applications.
        if data.consent_profile:
            if data.profile is not None:
                db.execute(
                    """
                    INSERT INTO profiles (user_id, major, grade_band, english_band, region_pref, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (user_id) DO UPDATE SET
                        major = excluded.major,
                        grade_band = excluded.grade_band,
                        english_band = excluded.english_band,
                        region_pref = excluded.region_pref,
                        updated_at = excluded.updated_at
                    """,
                    (
                        user_id,
                        data.profile.major,
                        data.profile.grade_band,
                        data.profile.english_band,
                        json.dumps(data.profile.region_pref, ensure_ascii=False),
                        now,
                    ),
                )
                accepted_profile = True
            else:
                db.execute("DELETE FROM profiles WHERE user_id = ?", (user_id,))

            # Full replace, keyed by school+college+program+batch+year (last one wins).
            unique_applications = {
                (a.school, a.college, a.program, a.batch, a.year): a for a in data.applications
            }
            db.execute("DELETE FROM applications WHERE user_id = ?", (user_id,))
            db.executemany(
                """
                INSERT INTO applications (user_id, school, college, program, batch, year, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (user_id, a.school, a.college, a.program, a.batch, a.year, a.status, now)
                    for a in unique_applications.values()
                ],
            )
            accepted_applications = len(unique_applications)
        else:
            db.execute("DELETE FROM profiles WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM applications WHERE user_id = ?", (user_id,))

        # AI Q&A: append-only and idempotent on (user_id, run_id, question_hash).
        if data.consent_ai_chat:
            for message in data.ai_messages:
                cursor = db.execute(
                    """
                    INSERT OR IGNORE INTO ai_messages (
                        user_id, run_id, question_hash, question, answer, redaction, created_at, received_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        message.run_id,
                        hashlib.sha256(message.question.encode("utf-8")).hexdigest(),
                        message.question,
                        message.answer,
                        message.redaction,
                        message.created_at,
                        now,
                    ),
                )
                accepted_ai += cursor.rowcount
        else:
            # Consent withdrawn: remove what was shared under it.
            db.execute("DELETE FROM ai_messages WHERE user_id = ?", (user_id,))

        if data.sync_state is not None:
            db.execute(
                """
                INSERT INTO sync_state (user_id, last_success_at, pending_count, last_error, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (user_id) DO UPDATE SET
                    last_success_at = excluded.last_success_at,
                    pending_count = excluded.pending_count,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    data.sync_state.last_success_at,
                    data.sync_state.pending_count,
                    data.sync_state.last_error,
                    now,
                ),
            )

        db.execute(
            """
            UPDATE users
               SET app_version = ?, last_seen_at = ?, last_sync_at = ?,
                   last_sync_result = 'ok', last_sync_ok_at = ?
             WHERE id = ?
            """,
            (data.app_version, now, now, now, user["id"]),
        )
        _record_sync_log(
            db,
            user_id,
            app_version=data.app_version,
            profile=accepted_profile,
            applications=accepted_applications,
            ai_messages=accepted_ai,
            result="ok",
        )

    current_app.logger.info(
        "sync ok user=%s profile=%s applications=%d ai_messages=%d",
        user_id,
        accepted_profile,
        accepted_applications,
        accepted_ai,
    )
    return jsonify(
        {
            "ok": True,
            "accepted": {
                "profile": accepted_profile,
                "applications": accepted_applications,
                "ai_messages": accepted_ai,
            },
            "server_time": now,
        }
    )


@bp.post("/delete-request")
def delete_request():
    user = require_user()
    now = utc_now_iso()
    with transaction(get_db()):
        get_db().execute(
            """
            UPDATE users
               SET delete_requested = 1, delete_requested_at = COALESCE(delete_requested_at, ?)
             WHERE id = ?
            """,
            (now, user["id"]),
        )
    return jsonify({"ok": True, "status": "delete_requested"})


@bp.get("/ping")
def ping():
    return jsonify({"ok": True, "server_time": utc_now_iso(), "api_version": API_VERSION})

"""Read/write queries for the admin UI."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from ..db import transaction
from ..timeutil import utc_now

USER_DATA_TABLES = ("profiles", "applications", "ai_messages", "sync_state", "sync_logs")
AI_MESSAGE_PAGE_SIZE = 200
USER_SYNC_LOG_LIMIT = 50


def _like(term: str) -> str:
    """Escape LIKE wildcards so a search term is matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# -- dashboard --------------------------------------------------------------
def dashboard_stats(db: sqlite3.Connection) -> dict[str, Any]:
    since = (utc_now() - timedelta(hours=24)).isoformat(timespec="seconds")
    row = db.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM users)                                              AS users,
            (SELECT COUNT(*) FROM users WHERE consent_profile = 1)                    AS consent_profile,
            (SELECT COUNT(*) FROM users WHERE consent_ai_chat = 1)                    AS consent_ai_chat,
            (SELECT COUNT(*) FROM users WHERE delete_requested = 1)                   AS delete_pending,
            (SELECT COUNT(*) FROM sync_logs WHERE result = 'ok' AND created_at >= ?)  AS sync_ok_24h,
            (SELECT COUNT(*) FROM sync_logs WHERE result = 'error' AND created_at >= ?) AS sync_failed_24h,
            (SELECT COUNT(*) FROM applications)                                       AS applications,
            (SELECT COUNT(*) FROM ai_messages)                                        AS ai_messages,
            (SELECT MAX(created_at) FROM sync_logs WHERE result = 'ok')               AS last_sync_ok_at
        """,
        (since, since),
    ).fetchone()
    return dict(row)


def top_schools(db: sqlite3.Connection, limit: int = 10) -> list[sqlite3.Row]:
    return db.execute(
        """
        SELECT school, COUNT(*) AS applications, COUNT(DISTINCT user_id) AS users
          FROM applications
         GROUP BY school
         ORDER BY applications DESC, users DESC, school ASC
         LIMIT ?
        """,
        (limit,),
    ).fetchall()


def status_distribution(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute(
        """
        SELECT status, COUNT(*) AS applications
          FROM applications
         GROUP BY status
         ORDER BY applications DESC, status ASC
        """
    ).fetchall()


# -- users ------------------------------------------------------------------
def list_users(
    db: sqlite3.Connection,
    *,
    q: str,
    consent: str,
    delete: str,
    sync: str,
    page: int,
    per_page: int,
) -> tuple[list[sqlite3.Row], int]:
    where: list[str] = []
    params: list[Any] = []

    if q:
        where.append(
            "(u.user_id LIKE ? ESCAPE '\\' OR p.major LIKE ? ESCAPE '\\' "
            "OR EXISTS (SELECT 1 FROM applications a "
            "           WHERE a.user_id = u.user_id AND a.school LIKE ? ESCAPE '\\'))"
        )
        pattern = _like(q)
        params.extend([pattern, pattern, pattern])

    if consent == "profile":
        where.append("u.consent_profile = 1")
    elif consent == "ai_chat":
        where.append("u.consent_ai_chat = 1")
    elif consent == "any":
        where.append("(u.consent_profile = 1 OR u.consent_ai_chat = 1)")
    elif consent == "none":
        where.append("(u.consent_profile = 0 AND u.consent_ai_chat = 0)")

    if delete == "yes":
        where.append("u.delete_requested = 1")
    elif delete == "no":
        where.append("u.delete_requested = 0")

    if sync == "ok":
        where.append("u.last_sync_result IN ('ok', 'delete_requested')")
    elif sync == "error":
        where.append("u.last_sync_result = 'error'")
    elif sync == "never":
        where.append("u.last_sync_at IS NULL")

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    total = db.execute(
        f"SELECT COUNT(*) FROM users u LEFT JOIN profiles p ON p.user_id = u.user_id {where_sql}",
        params,
    ).fetchone()[0]

    rows = db.execute(
        f"""
        SELECT u.*,
               p.major,
               p.grade_band,
               (SELECT COUNT(*) FROM applications a WHERE a.user_id = u.user_id) AS application_count
          FROM users u
          LEFT JOIN profiles p ON p.user_id = u.user_id
          {where_sql}
         ORDER BY u.last_seen_at DESC, u.id DESC
         LIMIT ? OFFSET ?
        """,
        [*params, per_page, (page - 1) * per_page],
    ).fetchall()
    return rows, total


def get_user(db: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()


def get_profile(db: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()


def get_applications(db: sqlite3.Connection, user_id: str) -> list[sqlite3.Row]:
    return db.execute(
        """
        SELECT * FROM applications
         WHERE user_id = ?
         ORDER BY school ASC, year ASC, batch ASC, college ASC, program ASC
        """,
        (user_id,),
    ).fetchall()


def get_ai_messages(
    db: sqlite3.Connection, user_id: str, limit: int = AI_MESSAGE_PAGE_SIZE
) -> tuple[list[sqlite3.Row], int]:
    total = db.execute("SELECT COUNT(*) FROM ai_messages WHERE user_id = ?", (user_id,)).fetchone()[0]
    rows = db.execute(
        "SELECT * FROM ai_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
    ).fetchall()
    return rows, total


def get_sync_state(db: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM sync_state WHERE user_id = ?", (user_id,)).fetchone()


def get_user_sync_logs(
    db: sqlite3.Connection, user_id: str, limit: int = USER_SYNC_LOG_LIMIT
) -> tuple[list[sqlite3.Row], int]:
    total = db.execute("SELECT COUNT(*) FROM sync_logs WHERE user_id = ?", (user_id,)).fetchone()[0]
    rows = db.execute(
        "SELECT * FROM sync_logs WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
    ).fetchall()
    return rows, total


def purge_user(db: sqlite3.Connection, user_id: str) -> dict[str, int]:
    """Permanently delete every row belonging to a user (including the user)."""
    deleted: dict[str, int] = {}
    with transaction(db):
        for table in USER_DATA_TABLES:
            cursor = db.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            deleted[table] = cursor.rowcount
        cursor = db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        deleted["users"] = cursor.rowcount
    return deleted


# -- sync logs --------------------------------------------------------------
def list_sync_logs(
    db: sqlite3.Connection,
    *,
    result: str,
    user_id: str,
    page: int,
    per_page: int,
) -> tuple[list[sqlite3.Row], int]:
    where: list[str] = []
    params: list[Any] = []
    if result in {"ok", "error", "delete_requested"}:
        where.append("result = ?")
        params.append(result)
    if user_id:
        where.append("user_id LIKE ? ESCAPE '\\'")
        params.append(_like(user_id))
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    total = db.execute(f"SELECT COUNT(*) FROM sync_logs {where_sql}", params).fetchone()[0]
    rows = db.execute(
        f"SELECT * FROM sync_logs {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*params, per_page, (page - 1) * per_page],
    ).fetchall()
    return rows, total

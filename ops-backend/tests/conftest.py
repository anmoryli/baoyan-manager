"""Shared fixtures and helpers for the ops-backend test-suite."""

from __future__ import annotations

import re
import secrets
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

# Make the application importable no matter which directory pytest is started from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app  # noqa: E402

ENROLL_KEY = "test-enroll-key-0123456789abcdef"
ADMIN_USER = "opsadmin"
ADMIN_PASSWORD = "ops-admin-password-123"

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@dataclass(frozen=True)
class Enrolled:
    client_id: str
    user_id: str
    token: str


def make_env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    instance = tmp_path / "instance"
    env = {
        "BYQ_OPS_INSTANCE": str(instance),
        "BYQ_OPS_DB": str(instance / "ops.db"),
        "BYQ_OPS_ENROLL_KEY": ENROLL_KEY,
        "BYQ_OPS_ADMIN_USER": ADMIN_USER,
        "BYQ_OPS_ADMIN_PASSWORD": ADMIN_PASSWORD,
        "BYQ_OPS_SECRET_KEY": "test-secret-key",
    }
    env.update(overrides)
    return env


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return make_env(tmp_path)


@pytest.fixture
def app(env: dict[str, str]):
    application = create_app(env=env)
    application.config["TESTING"] = True
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db_path(app) -> Path:
    return Path(app.config["OPS_DB_PATH"])


# -- helpers ----------------------------------------------------------------
def count_rows(db_path: Path, table: str, where: str = "", params: tuple = ()) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} {where}", params).fetchone()[0]
    finally:
        conn.close()


def fetch_all(db_path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def enroll(client, client_id: str | None = None) -> Enrolled:
    client_id = client_id or secrets.token_hex(16)
    response = client.post(
        "/api/v1/enroll",
        json={"enroll_key": ENROLL_KEY, "client_id": client_id, "app_version": "1.0.0"},
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    return Enrolled(client_id=client_id, user_id=body["user_id"], token=body["token"])


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def sync_payload(client_id: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "client_id": client_id,
        "app_version": "1.0.0",
        "sent_at": "2026-12-11T10:00:00+08:00",
        "consents": {"profile": True, "ai_chat": True},
        "profile": {
            "major": "计算机科学与技术",
            "grade_band": "前10%",
            "english_band": "六级",
            "region_pref": ["上海", "江苏"],
        },
        "applications": [
            {
                "school": "浙江大学",
                "college": "计算机科学与技术学院",
                "program": "计算机科学与技术",
                "batch": "夏令营",
                "status": "准备中",
                "year": 2027,
            }
        ],
        "ai_messages": [
            {
                "run_id": "r_0001",
                "question": "夏令营面试一般考什么？",
                "answer": "通常包括专业英语、专业课和综合面试。",
                "created_at": "2026-12-11T09:00:00+08:00",
                "redaction": "none",
            }
        ],
        "sync_state": {"last_success_at": "2026-12-11T09:30:00+08:00", "pending_count": 3, "last_error": None},
    }
    payload.update(overrides)
    return payload


def csrf_token(
    client, path: str = "/admin/login", base_url: str | None = None, environ_base: dict | None = None
) -> str:
    kwargs = {}
    if base_url is not None:
        kwargs["base_url"] = base_url
    if environ_base is not None:
        kwargs["environ_base"] = environ_base
    response = client.get(path, **kwargs)
    assert response.status_code == 200, response.get_data(as_text=True)
    match = CSRF_RE.search(response.get_data(as_text=True))
    assert match, "CSRF token not found in page"
    return match.group(1)


def login(
    client,
    username: str = ADMIN_USER,
    password: str = ADMIN_PASSWORD,
    base_url: str | None = None,
    environ_base: dict | None = None,
):
    kwargs = {}
    if base_url is not None:
        kwargs["base_url"] = base_url
    if environ_base is not None:
        kwargs["environ_base"] = environ_base
    token = csrf_token(client, **kwargs)
    return client.post(
        "/admin/login",
        data={"username": username, "password": password, "csrf_token": token},
        **kwargs,
    )


@pytest.fixture
def enrolled(client) -> Enrolled:
    return enroll(client)


@pytest.fixture
def seeded(client) -> Enrolled:
    """An enrolled user that has synced a full, valid payload."""
    user = enroll(client)
    response = client.post("/api/v1/sync", json=sync_payload(user.client_id), headers=auth(user.token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return user


@pytest.fixture
def admin(client):
    """A test client that is logged into the admin UI."""
    response = login(client)
    assert response.status_code == 302, response.get_data(as_text=True)
    return client


def check_private_file(path):
    import os
    import stat

    assert path.is_file()
    # Windows 的 stat 只反映只读标志，POSIX 系统逐位检查权限。
    mode = stat.S_IMODE(path.stat().st_mode)
    if os.name == "nt":
        assert mode & stat.S_IRUSR and mode & stat.S_IWUSR
    else:
        assert mode == 0o600

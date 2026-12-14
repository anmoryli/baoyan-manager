"""POST /api/v1/enroll."""

from __future__ import annotations

import hashlib
import re
import secrets

from conftest import ENROLL_KEY, auth, count_rows, enroll, fetch_all, sync_payload


def _enroll_body(client_id: str | None = None, **overrides):
    body = {
        "enroll_key": ENROLL_KEY,
        "client_id": client_id if client_id is not None else secrets.token_hex(16),
        "app_version": "1.0.0",
    }
    body.update(overrides)
    return body


def test_enroll_success(client):
    response = client.post("/api/v1/enroll", json=_enroll_body())
    assert response.status_code == 200
    body = response.get_json()
    assert set(body) == {"user_id", "token"}
    assert re.fullmatch(r"u_[0-9a-f]{16}", body["user_id"])
    assert re.fullmatch(r"[0-9a-f]{64}", body["token"])


def test_enroll_stores_only_the_token_hash(client, db_path):
    body = client.post("/api/v1/enroll", json=_enroll_body()).get_json()
    token = body["token"]

    stored = fetch_all(db_path, "SELECT token_hash FROM users")
    assert len(stored) == 1
    assert stored[0][0] == hashlib.sha256(token.encode("utf-8")).hexdigest()
    # The raw token is nowhere in the database file.
    assert token.encode("ascii") not in db_path.read_bytes()


def test_enroll_wrong_key(client, db_path):
    response = client.post("/api/v1/enroll", json=_enroll_body(enroll_key="wrong-key"))
    assert response.status_code == 401
    assert response.get_json() == {"error": "invalid_enroll_key"}
    assert count_rows(db_path, "users") == 0


def test_enroll_key_comparison_is_not_short_circuited(client):
    # A key that shares the prefix with the real one must still be rejected.
    response = client.post("/api/v1/enroll", json=_enroll_body(enroll_key=ENROLL_KEY[:-1]))
    assert response.status_code == 401


def test_enroll_invalid_client_id(client, db_path):
    for bad in ("A" * 32, "a" * 31, "a" * 33, "z" * 32, "", "0123456789abcdef0123456789abcdeg"):
        response = client.post("/api/v1/enroll", json=_enroll_body(bad))
        assert response.status_code == 400, bad
        assert response.get_json() == {"error": "invalid_value", "field": "client_id"}
    assert count_rows(db_path, "users") == 0


def test_enroll_missing_or_non_string_fields(client):
    for body in (
        {"enroll_key": ENROLL_KEY, "app_version": "1.0.0"},
        {"enroll_key": ENROLL_KEY, "client_id": 123, "app_version": "1.0.0"},
        {"enroll_key": ENROLL_KEY, "client_id": "a" * 32},
        {"enroll_key": ENROLL_KEY, "client_id": "a" * 32, "app_version": "x" * 201},
        {"client_id": "a" * 32, "app_version": "1.0.0"},
    ):
        response = client.post("/api/v1/enroll", json=body)
        assert response.status_code == 400, body
        assert response.get_json()["error"] == "invalid_value"


def test_enroll_rejects_unknown_fields(client):
    response = client.post("/api/v1/enroll", json=_enroll_body(device_name="张三的电脑"))
    assert response.status_code == 400
    assert response.get_json() == {"error": "unknown_fields", "fields": ["device_name"]}


def test_enroll_rejects_non_object_body(client):
    assert client.post("/api/v1/enroll", json=["a"]).status_code == 400
    response = client.post("/api/v1/enroll", data="not json", content_type="application/json")
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_json"}


def test_enroll_rotates_token_and_keeps_user_id(client, db_path):
    first = enroll(client)
    second = enroll(client, client_id=first.client_id)

    assert second.user_id == first.user_id
    assert second.token != first.token
    assert count_rows(db_path, "users") == 1

    # The old token is dead, the new one works.
    payload = sync_payload(first.client_id)
    assert client.post("/api/v1/sync", json=payload, headers=auth(first.token)).status_code == 401
    assert client.post("/api/v1/sync", json=payload, headers=auth(second.token)).status_code == 200


def test_enroll_rate_limit_per_ip(client, db_path):
    for _ in range(20):
        assert client.post("/api/v1/enroll", json=_enroll_body()).status_code == 200
    response = client.post("/api/v1/enroll", json=_enroll_body())
    assert response.status_code == 429
    assert response.get_json() == {"error": "rate_limited"}
    assert int(response.headers["Retry-After"]) >= 1
    assert count_rows(db_path, "users") == 20

    # Another address is unaffected.
    other = client.post(
        "/api/v1/enroll", json=_enroll_body(), environ_base={"REMOTE_ADDR": "203.0.113.7"}
    )
    assert other.status_code == 200


def test_enroll_without_configured_key_is_unavailable(tmp_path):
    from app import create_app
    from conftest import make_env

    env = make_env(tmp_path)
    env.pop("BYQ_OPS_ENROLL_KEY")
    app = create_app(env=env)
    response = app.test_client().post("/api/v1/enroll", json=_enroll_body(enroll_key="anything"))
    assert response.status_code == 503
    assert response.get_json() == {"error": "server_not_configured"}


def test_enroll_creates_wal_database(client, db_path):
    from app.db import connect

    client.post("/api/v1/enroll", json=_enroll_body())
    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()

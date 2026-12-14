"""GET /api/v1/ping, GET /healthz and POST /api/v1/delete-request."""

from __future__ import annotations

from datetime import datetime

from conftest import auth, count_rows, enroll, fetch_all, sync_payload


def test_ping(client):
    response = client.get("/api/v1/ping")
    assert response.status_code == 200
    body = response.get_json()
    assert set(body) == {"ok", "server_time", "api_version"}
    assert body["ok"] is True
    assert body["api_version"] == "1"
    parsed = datetime.fromisoformat(body["server_time"])
    assert parsed.tzinfo is not None


def test_ping_needs_no_auth_and_writes_nothing(client, db_path):
    assert client.get("/api/v1/ping").status_code == 200
    assert count_rows(db_path, "users") == 0


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_unknown_api_route_returns_json(client):
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.get_json() == {"error": "not_found"}


def test_wrong_method_returns_json(client):
    response = client.get("/api/v1/sync")
    assert response.status_code == 405
    assert response.get_json() == {"error": "method_not_allowed"}
    response = client.get("/api/v1/enroll")
    assert response.status_code == 405


def test_delete_request_stops_storage(client, db_path, seeded):
    response = client.post("/api/v1/delete-request", headers=auth(seeded.token))
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "status": "delete_requested"}

    state = fetch_all(db_path, "SELECT delete_requested, delete_requested_at FROM users")
    assert state[0][0] == 1
    assert state[0][1]

    # Idempotent: the original timestamp is kept.
    again = client.post("/api/v1/delete-request", headers=auth(seeded.token))
    assert again.status_code == 200
    assert again.get_json() == {"ok": True, "status": "delete_requested"}
    assert fetch_all(db_path, "SELECT delete_requested, delete_requested_at FROM users") == state

    # Subsequent syncs are accepted but store nothing.
    payload = sync_payload(
        seeded.client_id,
        profile={"major": "软件工程", "grade_band": "前5%", "english_band": "四级", "region_pref": []},
        applications=[
            {
                "school": "清华大学",
                "college": "计算机科学与技术系",
                "program": "计算机科学与技术",
                "batch": "预推免",
                "status": "已提交",
                "year": 2027,
            }
        ],
        ai_messages=[
            {
                "run_id": "r_new",
                "question": "新问题",
                "answer": "新回答",
                "created_at": "2026-12-11T11:00:00+08:00",
                "redaction": "none",
            }
        ],
    )
    response = client.post("/api/v1/sync", json=payload, headers=auth(seeded.token))
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["accepted"] == {"profile": False, "applications": 0, "ai_messages": 0}
    assert body["note"] == "delete_requested"
    assert datetime.fromisoformat(body["server_time"]).tzinfo is not None

    # Old data is kept until an operator purges it; nothing new was written.
    assert fetch_all(db_path, "SELECT major FROM profiles") == [("计算机科学与技术",)]
    assert fetch_all(db_path, "SELECT school FROM applications") == [("浙江大学",)]
    assert fetch_all(db_path, "SELECT run_id FROM ai_messages") == [("r_0001",)]
    assert fetch_all(db_path, "SELECT result FROM sync_logs ORDER BY id") == [("ok",), ("delete_requested",)]


def test_delete_request_before_any_sync(client, db_path, enrolled):
    assert client.post("/api/v1/delete-request", headers=auth(enrolled.token)).status_code == 200
    response = client.post(
        "/api/v1/sync", json=sync_payload(enrolled.client_id), headers=auth(enrolled.token)
    )
    assert response.status_code == 200
    assert response.get_json()["note"] == "delete_requested"
    for table in ("profiles", "applications", "ai_messages", "sync_state"):
        assert count_rows(db_path, table) == 0


def test_delete_request_requires_a_token(client, db_path, seeded):
    assert client.post("/api/v1/delete-request").status_code == 401
    assert client.post("/api/v1/delete-request", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert fetch_all(db_path, "SELECT delete_requested FROM users") == [(0,)]


def test_re_enrolling_does_not_lift_the_delete_request(client, seeded):
    client.post("/api/v1/delete-request", headers=auth(seeded.token))
    again = enroll(client, client_id=seeded.client_id)
    assert again.user_id == seeded.user_id
    response = client.post("/api/v1/sync", json=sync_payload(seeded.client_id), headers=auth(again.token))
    assert response.status_code == 200
    assert response.get_json()["note"] == "delete_requested"

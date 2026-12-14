"""POST /api/v1/sync — whitelist, consent gating, upserts, auth."""

from __future__ import annotations

import logging
import secrets

import pytest
from conftest import auth, count_rows, enroll, fetch_all, sync_payload

DATA_TABLES = ("profiles", "applications", "ai_messages", "sync_state")
# What a consent covers; sync_state is client bookkeeping and is always stored.
CONSENT_TABLES = ("profiles", "applications", "ai_messages")


def _db_bytes(db_path):
    return b"".join(path.read_bytes() for path in db_path.parent.iterdir() if path.is_file())


# -- happy path -------------------------------------------------------------
def test_sync_happy_path(client, db_path, enrolled):
    response = client.post(
        "/api/v1/sync", json=sync_payload(enrolled.client_id), headers=auth(enrolled.token)
    )
    assert response.status_code == 200
    body = response.get_json()
    assert set(body) == {"ok", "accepted", "server_time"}
    assert body["ok"] is True
    assert body["accepted"] == {"profile": True, "applications": 1, "ai_messages": 1}
    assert body["server_time"].endswith("+00:00")

    assert fetch_all(db_path, "SELECT major, grade_band, english_band, region_pref FROM profiles") == [
        ("计算机科学与技术", "前10%", "六级", '["上海", "江苏"]')
    ]
    assert fetch_all(
        db_path, "SELECT school, college, program, batch, year, status FROM applications"
    ) == [("浙江大学", "计算机科学与技术学院", "计算机科学与技术", "夏令营", 2027, "准备中")]
    assert fetch_all(db_path, "SELECT run_id, question, answer, redaction FROM ai_messages") == [
        ("r_0001", "夏令营面试一般考什么？", "通常包括专业英语、专业课和综合面试。", "none")
    ]
    assert fetch_all(db_path, "SELECT last_success_at, pending_count, last_error FROM sync_state") == [
        ("2026-12-11T09:30:00+08:00", 3, None)
    ]
    assert fetch_all(
        db_path,
        "SELECT result, error, profile_count, applications_count, ai_messages_count, ip_prefix, app_version"
        " FROM sync_logs",
    ) == [("ok", None, 1, 1, 1, "127.0.0.0/24", "1.0.0")]
    user = fetch_all(db_path, "SELECT last_sync_result, app_version FROM users")[0]
    assert user == ("ok", "1.0.0")


def test_api_responses_are_utf8_json(client, enrolled):
    response = client.get("/api/v1/ping")
    assert response.mimetype == "application/json"
    assert "charset=utf-8" in response.headers["Content-Type"].lower()

    payload = sync_payload(enrolled.client_id)
    payload["未知字段"] = "x"
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    raw = response.get_data(as_text=True)
    assert response.get_json()["fields"] == ["未知字段"]
    assert "未知字段" in raw  # real UTF-8, not \\uXXXX escapes
    assert "\\u672a" not in raw


def test_sync_profile_is_replaced(client, db_path, seeded):
    payload = sync_payload(
        seeded.client_id,
        profile={"major": "软件工程", "grade_band": "前5%", "english_band": "雅思 7.0", "region_pref": ["北京"]},
    )
    assert client.post("/api/v1/sync", json=payload, headers=auth(seeded.token)).status_code == 200
    assert fetch_all(db_path, "SELECT major, grade_band, english_band, region_pref FROM profiles") == [
        ("软件工程", "前5%", "雅思 7.0", '["北京"]')
    ]


def test_sync_null_profile_deletes_profile_but_keeps_applications(client, db_path, seeded):
    response = client.post(
        "/api/v1/sync", json=sync_payload(seeded.client_id, profile=None), headers=auth(seeded.token)
    )
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": False, "applications": 1, "ai_messages": 0}
    assert count_rows(db_path, "profiles") == 0
    assert count_rows(db_path, "applications") == 1


def test_sync_applications_are_replaced_by_the_full_list(client, db_path, seeded):
    new_applications = [
        {
            "school": "上海交通大学",
            "college": "电子信息与电气工程学院",
            "program": "计算机科学与技术",
            "batch": "预推免",
            "status": "已提交",
            "year": 2027,
        },
        {
            "school": "复旦大学",
            "college": "计算机科学技术学院",
            "program": "计算机科学与技术",
            "batch": "夏令营",
            "status": "已入营",
            "year": 2027,
        },
    ]
    response = client.post(
        "/api/v1/sync",
        json=sync_payload(seeded.client_id, applications=new_applications),
        headers=auth(seeded.token),
    )
    assert response.status_code == 200
    assert response.get_json()["accepted"]["applications"] == 2
    schools = {row[0] for row in fetch_all(db_path, "SELECT school FROM applications")}
    assert schools == {"上海交通大学", "复旦大学"}


def test_sync_duplicate_application_keys_keep_the_last_one(client, db_path, enrolled):
    application = sync_payload(enrolled.client_id)["applications"][0]
    payload = sync_payload(
        enrolled.client_id, applications=[application, {**application, "status": "已提交"}]
    )
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"]["applications"] == 1
    assert fetch_all(db_path, "SELECT status FROM applications") == [("已提交",)]


def test_sync_ai_messages_are_idempotent(client, db_path, seeded):
    payload = sync_payload(seeded.client_id)
    response = client.post("/api/v1/sync", json=payload, headers=auth(seeded.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"]["ai_messages"] == 0
    assert count_rows(db_path, "ai_messages") == 1

    # A new message in the same run is appended; the old one is untouched.
    extra = dict(payload["ai_messages"][0], question="需要准备哪些材料？", answer="成绩单、推荐信、个人陈述。")
    payload["ai_messages"] = [payload["ai_messages"][0], extra]
    response = client.post("/api/v1/sync", json=payload, headers=auth(seeded.token))
    assert response.get_json()["accepted"]["ai_messages"] == 1
    assert count_rows(db_path, "ai_messages") == 2


def test_sync_optional_fields_may_be_omitted(client, enrolled):
    payload = sync_payload(enrolled.client_id)
    for key in ("sent_at", "ai_messages", "sync_state"):
        payload.pop(key)
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": True, "applications": 1, "ai_messages": 0}


# -- whitelist --------------------------------------------------------------
def test_smuggled_fields_are_rejected_and_nothing_is_stored(client, db_path, enrolled):
    payload = sync_payload(enrolled.client_id)
    payload["ocr_text"] = "保研材料 OCR 文本"
    payload["file_path"] = "C:\\Users\\student\\resume.pdf"
    payload["email_password"] = "hunter2"
    payload["profile"]["nickname"] = "小明"
    payload["applications"][0]["file_path"] = "D:\\文书\\个人陈述.docx"
    payload["ai_messages"][0]["ocr_text"] = "成绩单"

    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {
        "error": "unknown_fields",
        "fields": [
            "ocr_text",
            "file_path",
            "email_password",
            "profile.nickname",
            "applications[0].file_path",
            "ai_messages[0].ocr_text",
        ],
    }
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0
    assert fetch_all(db_path, "SELECT result, error FROM sync_logs") == [("error", "unknown_fields")]
    assert fetch_all(db_path, "SELECT last_sync_result FROM users") == [("error",)]

    raw = _db_bytes(db_path)
    for marker in ("OCR", "resume.pdf", "hunter2", "小明", "个人陈述"):
        assert marker.encode("utf-8") not in raw


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda p: p.update(extra="x"), ["extra"]),
        (lambda p: p["consents"].update(marketing=True), ["consents.marketing"]),
        (lambda p: p["profile"].update(phone="13800000000"), ["profile.phone"]),
        (lambda p: p["applications"][0].update(note="备注"), ["applications[0].note"]),
        (lambda p: p["ai_messages"][0].update(model="gpt-x"), ["ai_messages[0].model"]),
        (lambda p: p["sync_state"].update(queue="q"), ["sync_state.queue"]),
        (lambda p: p["applications"].append({"school": "x", "local_path": "/tmp"}), ["applications[1].local_path"]),
    ],
)
def test_unknown_fields_at_every_level(client, db_path, enrolled, mutate, expected):
    payload = sync_payload(enrolled.client_id)
    mutate(payload)
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "unknown_fields", "fields": expected}
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0


def test_unknown_fields_are_rejected_even_without_consent(client, db_path, enrolled):
    payload = sync_payload(
        enrolled.client_id,
        consents={"profile": False, "ai_chat": False},
        ai_messages=[{"run_id": "r", "question": "q", "answer": "a", "created_at": None, "redaction": "none", "ocr_text": "x"}],
    )
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json()["fields"] == ["ai_messages[0].ocr_text"]


# -- consent gating ---------------------------------------------------------
def test_profile_consent_off_stores_nothing(client, db_path, enrolled):
    payload = sync_payload(enrolled.client_id, consents={"profile": False, "ai_chat": False})
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": False, "applications": 0, "ai_messages": 0}
    for table in CONSENT_TABLES:
        assert count_rows(db_path, table) == 0
    # Only the client's own sync bookkeeping is kept.
    assert fetch_all(db_path, "SELECT pending_count FROM sync_state") == [(3,)]


def test_ai_consent_off_ignores_messages(client, db_path, enrolled):
    payload = sync_payload(enrolled.client_id, consents={"profile": True, "ai_chat": False})
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": True, "applications": 1, "ai_messages": 0}
    assert count_rows(db_path, "ai_messages") == 0
    assert count_rows(db_path, "profiles") == 1


def test_missing_consent_keys_default_to_no_consent(client, db_path, enrolled):
    response = client.post(
        "/api/v1/sync", json=sync_payload(enrolled.client_id, consents={}), headers=auth(enrolled.token)
    )
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": False, "applications": 0, "ai_messages": 0}
    for table in CONSENT_TABLES:
        assert count_rows(db_path, table) == 0


def test_missing_consents_object_is_rejected(client, enrolled):
    payload = sync_payload(enrolled.client_id)
    del payload["consents"]
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_value", "field": "consents"}


def test_revoking_consent_deletes_stored_data(client, db_path, seeded):
    payload = sync_payload(seeded.client_id, consents={"profile": False, "ai_chat": False})
    response = client.post("/api/v1/sync", json=payload, headers=auth(seeded.token))
    assert response.status_code == 200
    for table in CONSENT_TABLES:
        assert count_rows(db_path, table) == 0


def test_consent_timestamps_track_changes(client, db_path, enrolled, monkeypatch):
    import app.api.routes as routes

    # A deterministic clock: every call returns a later second.
    ticks = iter(f"2026-12-11T00:00:{i:02d}+00:00" for i in range(1, 60))
    monkeypatch.setattr(routes, "utc_now_iso", lambda: next(ticks))

    client.post("/api/v1/sync", json=sync_payload(enrolled.client_id), headers=auth(enrolled.token))
    first = fetch_all(db_path, "SELECT consent_profile, consent_profile_at, consent_ai_chat, consent_ai_chat_at FROM users")[0]
    assert first[0] == 1 and first[1] and first[2] == 1 and first[3]

    client.post("/api/v1/sync", json=sync_payload(enrolled.client_id), headers=auth(enrolled.token))
    second = fetch_all(db_path, "SELECT consent_profile_at, consent_ai_chat_at FROM users")[0]
    assert second == (first[1], first[3])

    client.post(
        "/api/v1/sync",
        json=sync_payload(enrolled.client_id, consents={"profile": True, "ai_chat": False}),
        headers=auth(enrolled.token),
    )
    third = fetch_all(db_path, "SELECT consent_profile_at, consent_ai_chat, consent_ai_chat_at FROM users")[0]
    assert third[0] == first[1]
    assert third[1] == 0
    assert third[2] != first[3]


# -- values -----------------------------------------------------------------
@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda p: p["applications"][0].update(batch="冬令营"), "applications[0].batch"),
        (lambda p: p["applications"][0].update(status="已拒绝"), "applications[0].status"),
        (lambda p: p["applications"][0].update(year=2036), "applications[0].year"),
        (lambda p: p["applications"][0].update(year=2019), "applications[0].year"),
        (lambda p: p["applications"][0].update(year="2027"), "applications[0].year"),
        (lambda p: p["applications"][0].update(year=True), "applications[0].year"),
        (lambda p: p["profile"].update(grade_band="前1%"), "profile.grade_band"),
        (lambda p: p["ai_messages"][0].update(redaction="partial"), "ai_messages[0].redaction"),
    ],
)
def test_invalid_enum_and_range_values(client, db_path, enrolled, mutate, field):
    payload = sync_payload(enrolled.client_id)
    mutate(payload)
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_value", "field": field}
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0
    assert fetch_all(db_path, "SELECT error FROM sync_logs") == [(f"invalid_value:{field}",)]


@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda p: p["ai_messages"][0].update(question="问" * 2001), "ai_messages[0].question"),
        (lambda p: p["ai_messages"][0].update(answer="答" * 2001), "ai_messages[0].answer"),
        (lambda p: p["ai_messages"][0].update(question=123), "ai_messages[0].question"),
        (lambda p: p["ai_messages"][0].pop("redaction"), "ai_messages[0].redaction"),
        (lambda p: p["ai_messages"][0].update(created_at="昨天"), "ai_messages[0].created_at"),
        (lambda p: p["profile"].update(major="专" * 201), "profile.major"),
        (lambda p: p["profile"].update(region_pref=["城市"] * 11), "profile.region_pref"),
        (lambda p: p["profile"].update(region_pref="上海"), "profile.region_pref"),
        (lambda p: p["profile"].update(region_pref=[1]), "profile.region_pref"),
        (lambda p: p.update(profile="计算机"), "profile"),
        (lambda p: p.update(applications={}), "applications"),
        (lambda p: p.update(applications=[dict(p["applications"][0])] * 201), "applications"),
        (lambda p: p.update(ai_messages=[dict(p["ai_messages"][0])] * 201), "ai_messages"),
        (lambda p: p.update(consents={"profile": "yes", "ai_chat": False}), "consents.profile"),
        (lambda p: p.update(consents={"profile": True, "ai_chat": 1}), "consents.ai_chat"),
        (lambda p: p.update(sent_at="昨天"), "sent_at"),
        (lambda p: p.update(sync_state={"pending_count": -1}), "sync_state.pending_count"),
        (lambda p: p.update(sync_state={"pending_count": "3"}), "sync_state.pending_count"),
        (lambda p: p.update(sync_state={"last_error": "错" * 201}), "sync_state.last_error"),
        (lambda p: p.update(app_version="v" * 201), "app_version"),
        (lambda p: p.update(client_id="not-a-client-id"), "client_id"),
        (lambda p: p.update(client_id=secrets.token_hex(16)), "client_id"),
    ],
)
def test_type_and_length_limits(client, db_path, enrolled, mutate, field):
    payload = sync_payload(enrolled.client_id)
    mutate(payload)
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_value", "field": field}
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0


def test_limits_are_inclusive(client, db_path, enrolled):
    application = sync_payload(enrolled.client_id)["applications"][0]
    payload = sync_payload(
        enrolled.client_id,
        app_version="v" * 200,
        profile={
            "major": "专" * 200,
            "grade_band": "未填写",
            "english_band": "英" * 200,
            "region_pref": [f"城市{i}" for i in range(10)],
        },
        applications=[{**application, "school": f"{'校' * (200 - len(str(i)))}{i}"} for i in range(200)],
        ai_messages=[
            {
                "run_id": f"r_{i}",
                "question": "问" * 2000 if i == 0 else "短问题",
                "answer": "答" * 2000 if i == 0 else "短回答",
                "created_at": "2026-12-11T09:00:00+08:00",
                "redaction": "quoted_material_removed",
            }
            for i in range(200)
        ],
    )
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 200
    assert response.get_json()["accepted"] == {"profile": True, "applications": 200, "ai_messages": 200}


def test_invalid_json_body(client, enrolled):
    response = client.post(
        "/api/v1/sync", data="{not json", content_type="application/json", headers=auth(enrolled.token)
    )
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_json"}
    response = client.post("/api/v1/sync", data="", headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_json"}
    response = client.post("/api/v1/sync", json=["list"], headers=auth(enrolled.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_json"}


def test_oversized_body_is_rejected_with_413(client, db_path, enrolled):
    payload = sync_payload(enrolled.client_id)
    payload["ai_messages"][0]["question"] = "问" * (600 * 1024)
    response = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
    assert response.status_code == 413
    assert response.get_json() == {"error": "payload_too_large"}
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0


# -- auth -------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer not-a-token"},
        {"Authorization": "Bearer " + "0" * 64},
        {"Authorization": "bearer " + "0" * 63},
    ],
)
def test_sync_requires_a_valid_token(client, db_path, enrolled, headers):
    response = client.post("/api/v1/sync", json=sync_payload(enrolled.client_id), headers=headers)
    assert response.status_code == 401
    assert response.get_json() == {"error": "unauthorized"}
    for table in DATA_TABLES:
        assert count_rows(db_path, table) == 0


def test_bearer_scheme_is_case_insensitive(client, enrolled):
    response = client.post(
        "/api/v1/sync",
        json=sync_payload(enrolled.client_id),
        headers={"Authorization": f"bearer {enrolled.token}"},
    )
    assert response.status_code == 200


def test_users_cannot_read_or_write_each_other(client, db_path):
    alice = enroll(client)
    bob = enroll(client)
    client.post("/api/v1/sync", json=sync_payload(alice.client_id), headers=auth(alice.token))
    # Bob syncs his own (empty) profile; Alice's data is untouched.
    client.post(
        "/api/v1/sync",
        json=sync_payload(bob.client_id, profile=None, applications=[], ai_messages=[]),
        headers=auth(bob.token),
    )
    assert fetch_all(db_path, "SELECT user_id, major FROM profiles") == [(alice.user_id, "计算机科学与技术")]
    # Bob cannot claim Alice's client id with his own token.
    response = client.post("/api/v1/sync", json=sync_payload(alice.client_id), headers=auth(bob.token))
    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid_value", "field": "client_id"}


# -- logging ----------------------------------------------------------------
def test_request_bodies_are_never_logged(client, enrolled, caplog):
    marker = "绝密标记-7f3a9c"
    payload = sync_payload(enrolled.client_id)
    payload["ai_messages"][0]["question"] = marker

    with caplog.at_level(logging.DEBUG):
        ok = client.post("/api/v1/sync", json=payload, headers=auth(enrolled.token))
        bad = client.post("/api/v1/sync", json={**payload, "ocr_text": marker}, headers=auth(enrolled.token))
    assert ok.status_code == 200
    assert bad.status_code == 400

    assert caplog.records, "expected the request to produce at least one log record"
    for record in caplog.records:
        rendered = record.getMessage() + repr(record.args) + str(record.exc_info)
        assert marker not in rendered

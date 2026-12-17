"""用测试收件箱验证注册、换机和失败路径。"""
import pytest
from conftest import auth, sync_payload, ENROLL_KEY
from app.api import email_login

EMAIL = "a@example.com"
CID = "a" * 32


@pytest.fixture
def mailbox(monkeypatch):
    sent = {}
    monkeypatch.setattr(email_login, "deliver", lambda addr, code: sent.update({addr: code}))
    return sent


def send(client):
    return client.post("/api/v1/email/send", json={"email": EMAIL})


def login(client, code, cid=CID, headers=None):
    return client.post("/api/v1/email/login", json={"email": EMAIL, "client_id": cid, "code": code}, headers=headers)


def test_register_and_move(client, mailbox, monkeypatch):
    assert send(client).status_code == 200
    assert send(client).status_code == 429
    first = login(client, mailbox[EMAIL]).get_json()
    assert login(client, mailbox[EMAIL]).status_code == 401
    assert client.post("/api/v1/enroll", json=dict(client_id=CID, enroll_key=ENROLL_KEY, app_version="1.0")).status_code == 403
    now = email_login.time.time()
    monkeypatch.setattr(email_login.time, "time", lambda: now + 61)
    assert send(client).status_code == 200
    second = login(client, mailbox[EMAIL], "b"*32).get_json()
    assert first["user_id"] == second["user_id"]
    assert first["token"] != second["token"]
    assert client.post("/api/v1/sync", json=sync_payload(CID), headers=auth(first["token"])).status_code == 401
    assert client.post("/api/v1/sync", json=sync_payload("b"*32), headers=auth(second["token"])).status_code == 200


def test_expired_and_exhausted(client, mailbox, monkeypatch):
    assert send(client).status_code == 200
    wrong = "999999" if mailbox[EMAIL] != "999999" else "111111"
    for _ in range(5):
        assert login(client, wrong).status_code == 401
    assert login(client, mailbox[EMAIL]).status_code == 401
    now = email_login.time.time()
    monkeypatch.setattr(email_login.time, "time", lambda: now + 61)
    assert send(client).status_code == 200
    monkeypatch.setattr(email_login.time, "time", lambda: now + 362)
    assert login(client, mailbox[EMAIL]).status_code == 401


def test_existing_device(client, enrolled, mailbox):
    assert send(client).status_code == 200
    result = login(client, mailbox[EMAIL], enrolled.client_id, auth(enrolled.token))
    assert result.get_json()["user_id"] == enrolled.user_id


def test_mail_error(client, monkeypatch):
    def fail(addr, code):
        raise OSError("test")
    monkeypatch.setattr(email_login, "deliver", fail)
    assert send(client).status_code == 503

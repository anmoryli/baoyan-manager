"""激活走完整本机接口，只替换外部 HTTP 和系统凭据库。"""
import keyring
import pytest
import requests

from byq import config, db
from byq.services import sync
from tests.fakes import make_memory_keyring


@pytest.fixture
def activation(clean_db, monkeypatch):
    monkeypatch.setattr("byq.services.devices.login_headers", lambda: {"X-Device-Key": "test"})
    ring = make_memory_keyring()
    monkeypatch.setattr(keyring, "get_password", ring.get_password)
    monkeypatch.setattr(keyring, "set_password", ring.set_password)
    calls = []
    replies = []

    def send(session, request, **opts):
        assert opts["verify"] and not opts["allow_redirects"]
        assert "Authorization" not in request.headers
        calls.append(request)
        response = requests.Response()
        response.status_code, data = replies.pop(0)
        response._content = db.jdumps(data).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    return calls, replies, ring


def test_activate_and_rotate(client, activation):
    import json
    calls, replies, ring = activation
    cid = sync.client_id()
    for host, token in [("http://175.24.205.213", "d"*64), ("https://first.example", "a"*64), ("https://first.example", "b"*64),
                        ("https://next.example", "c"*64)]:
        replies.extend([(200, {}), (200, dict(token=token, user_id="user"))])
        result = client.post("/api/privacy/activate", json=dict(code="one-time", server_url=host))
        assert result.get_json() == {"ok": True}
        assert calls[-2].method == "GET" and calls[-2].url == host + "/api/v1/ping"
        assert calls[-1].method == "POST" and calls[-1].url == host + "/api/v2/activate"
        assert json.loads(calls[-1].body) == dict(code="one-time", client_id=cid, app_version=config.APP_VERSION)
        assert sync._get_token(cid) == token
        assert sync.get_config()["user_id"] == "user"
        assert token not in str(db.q("SELECT * FROM settings"))
    db.set_setting("ops_server_url", "https://first.example")
    assert sync._get_token(cid) is None


def test_reject_unsafe_activation(client, activation, monkeypatch):
    calls, replies, ring = activation
    endpoint = "/api/privacy/activate"
    assert not client.post(endpoint, json=dict(code="test", server_url="http://example.org")).get_json()["ok"]
    assert not calls
    replies.append((302, {}))
    assert not client.post(endpoint, json=dict(code="test")).get_json()["ok"]
    assert len(calls) == 1
    replies.extend([(200, {}), (200, dict(token="A"*64, user_id="user"))])
    assert not client.post(endpoint, json=dict(code="test")).get_json()["ok"]

    def fail(*args):
        raise RuntimeError("locked")

    monkeypatch.setattr(keyring, "set_password", fail)
    replies.extend([(200, {}), (200, dict(token="a"*64, user_id="user"))])
    assert not client.post(endpoint, json=dict(code="test")).get_json()["ok"]
    assert not sync.get_config()["enrolled"]
    assert "a"*64 not in str(db.q("SELECT * FROM settings"))

"""测试使用临时服务器密钥和虚构网卡，验证桌面端与服务端的签名契约。"""
import base64
import json
import time
import keyring
import pytest
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from byq import db
from byq.services import devices, sync
from tests.fakes import make_memory_keyring


@pytest.fixture(scope="module")
def server_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


@pytest.fixture
def session(client, app, clean_db, monkeypatch, server_key):
    ring = make_memory_keyring()
    for op in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, op, getattr(ring, op))
    monkeypatch.setitem(app.extensions, "device_check", devices.allowed)
    devices.lock()
    monkeypatch.setattr(devices, "_server_key", server_key.public_key)
    monkeypatch.setattr(devices.device_identity, "permanent_mac", lambda: "00:11:22:33:44:55")
    state = dict(mode="bound", calls=[])
    def post(self, url, **kwargs):
        action = url.rsplit("/", 1)[-1]
        assert not kwargs["allow_redirects"] and not self.trust_env
        assert kwargs["headers"]["Authorization"] == "Bearer " + "a"*64
        raw = base64.b64decode(kwargs["json"]["payload"])
        data = json.loads(raw)
        assert action == data["action"]
        assert kwargs["headers"]["Idempotency-Key"] == data["nonce"]
        public = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(data["public_key"]))
        public.verify(base64.b64decode(kwargs["json"]["signature"]), raw)
        assert b"00:11:22:33:44:55" not in raw
        assert server_key.decrypt(base64.b64decode(data["mac_box"]), padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)) == b"00:11:22:33:44:55"
        state["calls"].append(data)
        mode = state["mode"]
        if mode == "offline":
            raise requests.Timeout()
        if mode == "replay":
            return state["saved"]
        rows = []
        if mode in ("bound", "limit", "forged"):
            rows = [dict(device_id=f"dev_{i}", mac_mask="**:**:**:**:44:55", current=i == 0 and mode != "limit",
                         bound_at="2026-12-17T00:00:00+08:00", last_seen_at="2026-12-17T00:00:00+08:00")
                    for i in range(2)]
        result = {k:data[k] for k in ("action", "nonce", "client_id", "user_id")}
        result.update(state="bound" if mode == "forged" else mode, devices=rows)
        reply = json.dumps(result).encode()
        signature = server_key.sign(reply, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
        r = requests.Response()
        r.status_code = 200
        r._content = json.dumps(dict(payload=devices._b64(reply), signature=devices._b64(
            b"invalid" if mode == "forged" else signature))).encode()
        state["saved"] = r
        return r
    monkeypatch.setattr(requests.Session, "post", post)
    yield state
    devices.lock()


def login():
    db.set_setting("ops_server_url", sync.PUBLIC_SERVER)
    db.set_setting("ops_user_id", "user")
    sync._set_token(sync.client_id(), "a"*64, sync.PUBLIC_SERVER)


def test_launch_and_unbind(client, session):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/devices/status").get_json()["state"] == "login"
    assert client.get("/api/profile").status_code == 403
    login()
    assert client.get("/api/profile").status_code == 403
    assert client.post("/api/devices/bind", json={}).get_json()["allowed"]
    assert client.get("/api/profile").status_code == 200
    session["mode"] = "revoked"
    result = client.post("/api/devices/unbind", json={"device_id": "dev_0"}).get_json()
    assert session["calls"][-1]["target_id"] == "dev_0"
    assert not result["allowed"] and not result["config"]["enrolled"]
    assert client.get("/api/profile").status_code == 403
    assert sync._get_token(sync.client_id()) is None


@pytest.mark.parametrize("mode", ["limit", "conflict", "offline", "forged", "replay", "unbound"])
def test_lock_on_invalid_proof(client, session, mode):
    login()
    assert client.get("/api/devices/status").get_json()["allowed"]
    session["mode"] = mode
    answer = client.get("/api/devices/status").get_json()
    assert not answer["allowed"]
    assert client.get("/api/profile").status_code == 403
    if mode == "limit":
        assert len(answer["devices"]) == 2
        session["mode"] = "unbound"
        assert client.post("/api/devices/unbind", json={"device_id": "dev_1"}).get_json()["state"] == "unbound"
        session["mode"] = "bound"
        assert client.post("/api/devices/bind", json={}).get_json()["allowed"]


def test_grant_expires_and_cannot_be_copied(client, session, monkeypatch):
    login()
    assert devices.update()["allowed"]
    db.set_setting("ops_user_id", "someone_else")
    assert not devices.allowed()
    db.set_setting("ops_user_id", "user")
    monkeypatch.setattr(devices, "_until", time.monotonic() - 1)
    assert client.get("/api/profile").status_code == 403

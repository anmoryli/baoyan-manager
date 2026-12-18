"""模型发布和桌面请求联调，只替换供应商网络连接。"""

import io
import uuid

from cryptography.fernet import Fernet
from conftest import auth, csrf_token
from app import ai_provider

CONFIG = "/api/v1/ai/config"
CHAT = "/api/v1/ai/chat/completions"
MODELS = "/admin/models"
STREAM = b'data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n'


def test_permissions(client):
    assert client.get(MODELS).status_code == 302
    assert client.get(CONFIG).status_code == 401


def test_frames_keeps_utf8_bytes():
    """中文 SSE 按 UTF-8 字节原样转发，不能被当 latin-1 解码后再编码。"""
    src = io.BytesIO(
        'data: {"choices":[{"delta":{"content":"示例大学"}}]}\n\ndata: [DONE]\n\n'.encode("utf-8")
    )
    out = b"".join(ai_provider.frames(src))
    assert "示例大学".encode("utf-8") in out
    # 双重编码的痕迹：UTF-8 字节被逐个当 latin-1 字符再编码
    assert b"\xc3\xa4" not in out


def test_publish_and_send(admin, enrolled, monkeypatch):
    monkeypatch.setenv("BYQ_OPS_AI_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(
        ai_provider,
        "send",
        lambda row, body: io.BytesIO(STREAM if body["stream"] else b'{"choices":[]}'),
    )
    csrf = csrf_token(admin, path=MODELS)

    def change(path, revision=0, **data):
        return admin.post(
            MODELS + path,
            data=dict(csrf_token=csrf, expected_revision=revision, **data),
        )

    headers = auth(enrolled.token)
    assert not admin.get(CONFIG, headers=headers).json["enabled"]
    assert (
        change(
            "",
            model="demo",
            display_name="混元",
            mode="json_local",
            token="sample_secret",
        ).status_code
        == 302
    )
    assert change("/1/publish").status_code == 422
    assert change("/1/test").status_code == 302
    assert change("/1/publish").status_code == 302
    assert change("/1/disable").status_code == 409
    result = admin.get(CONFIG, headers=headers)
    assert result.json["revision"] == 1
    assert b"sample_secret" not in result.data + admin.get(MODELS).data
    assert (
        admin.get(
            CONFIG, headers={**headers, "If-None-Match": result.headers["ETag"]}
        ).status_code
        == 304
    )
    body = dict(messages=[dict(role="user", content="hello")], stream=True)
    headers.update({"Idempotency-Key": str(uuid.uuid4()), "X-Config-Revision": "0"})
    assert admin.post(CHAT, headers=headers, json=body).status_code == 409
    headers["X-Config-Revision"] = "1"
    assert admin.post(CHAT, headers=headers, json=body).data == STREAM
    assert admin.post(CHAT, headers=headers, json=body).status_code == 409
    headers["Idempotency-Key"] = str(uuid.uuid4())
    assert admin.post(CHAT, headers=headers, json=dict(body, stream=False)).json == {
        "choices": []
    }
    monkeypatch.setattr(
        ai_provider,
        "send",
        lambda row, body: io.BytesIO(STREAM[: STREAM.index(b"data: [DONE]")]),
    )
    headers["Idempotency-Key"] = str(uuid.uuid4())
    assert b"upstream_interrupted" in admin.post(CHAT, headers=headers, json=body).data
    assert change("/1/disable", 1).status_code == 302
    monkeypatch.setattr(ai_provider, "send", lambda row, body: io.BytesIO(STREAM))
    assert change("/1/rollback", 2).status_code == 302
    assert admin.get(CONFIG, headers=headers).json["revision"] == 3

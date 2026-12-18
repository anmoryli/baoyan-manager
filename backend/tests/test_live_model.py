"""验证服务器决定模型、断线读取本机配置以及流式结束标记。"""
import json
import httpx
import pytest
import requests
from byq.services import llm, sync, agent
from byq.services.model_transport import ConfirmedStream


@pytest.fixture
def device(monkeypatch):
    monkeypatch.setattr(llm, "_cached", None)
    monkeypatch.setattr(sync, "get_config", lambda: dict(server_url=sync.PUBLIC_SERVER, enrolled=True,
                                                       client_id="test", ca_cert_path=""))
    monkeypatch.setattr(sync, "_get_token", lambda cid: "d"*64)
    monkeypatch.setattr(llm, "_local_config", lambda: dict(model="local", api_key="local-key", base_url="https://local"))
    return dict(enabled=True, mode="json_local", revision=7, model="first")


def reply(data, status=200):
    r = requests.Response()
    r.status_code = status
    r.headers["ETag"] = '"ai-7"'
    r._content = json.dumps(data).encode()
    return r


def test_recheck_each_question(client, device, monkeypatch):
    calls, used = [], []
    responses = iter([reply(device), reply(None, 304), reply(dict(device, revision=8, model="second"))])

    def get(self, url, **kw):
        assert url == "http://175.24.205.213/api/v1/ai/config"
        assert not kw["allow_redirects"] and kw["verify"]
        calls.append(kw["headers"])
        return next(responses)

    def start(*args, snapshot, **kw):
        used.append(snapshot["model"])
        return {"run_id": "r"}

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(agent, "start_run", start)
    for _ in range(3):
        assert client.post("/api/ai/runs", json={"question": "测试"}).status_code == 200
    assert used == ["first", "first", "second"]
    assert [c.get("If-None-Match") for c in calls] == [None, '"ai-7"', '"ai-7"']


def test_unreachable_vs_disabled(device, monkeypatch):
    monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: reply(device))
    assert llm.status()["api_key_hint"] == ""
    def timeout(*args, **kw):
        raise requests.Timeout()
    monkeypatch.setattr(requests.Session, "get", timeout)
    assert llm.ensure_ready()["model"] == "local"
    for result in [reply({"enabled": False}), reply({}, 401), reply({}, 403)]:
        monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: result)
        with pytest.raises(llm.NotConfigured):
            llm.ensure_ready()


def test_headers_and_stream(device, monkeypatch):
    monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: reply(device))
    calls = []
    def send(self, request):
        assert str(request.url) == "http://175.24.205.213/api/v1/ai/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + "d"*64
        assert request.headers["X-Config-Revision"] == "7"
        calls.append(request.headers["Idempotency-Key"])
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        data = b'data: {"id":"x","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, headers={"Content-Type":"text/event-stream"}, stream=httpx.ByteStream(data))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    model = llm.chat_model()
    for _ in range(2):
        assert "".join(c.content for c in model.stream("hi")) == "ok"
    assert calls[0] == calls[1] != calls[2]


@pytest.mark.parametrize("ending", [b"", b'event: error\ndata: {"error":"upstream_interrupted"}\n\n'])
def test_partial_answer_fails(ending):
    data = b"data: {broken}\n\ndata: {}\n\n" + ending
    frames = iter(ConfirmedStream(httpx.Response(200, stream=httpx.ByteStream(data))))
    assert next(frames) == b"data: {}\n\n"
    with pytest.raises(RuntimeError):
        next(frames)


def test_repair_double_encoded_chinese():
    """服务器旧版把 UTF-8 当 latin-1 再编码，客户端要还原成正常中文。"""
    # "中国" 的 UTF-8 字节被逐个当 latin-1 字符后再 UTF-8 编码
    broken = b'data: {"choices":[{"delta":{"content":"\xc3\xa4\xc2\xb8\xc2\xad\xc3\xa5\xc2\x9b\xc2\xbd"}}]}\n\ndata: [DONE]\n\n'
    frames = list(ConfirmedStream(httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, stream=httpx.ByteStream(broken))))
    assert "中国".encode("utf-8") in frames[0]
    assert frames[1] == b"data: [DONE]\n\n"


def test_repair_keeps_normal_text():
    """正常中文和英文都不会被还原逻辑改坏。"""
    ok = 'data: {"choices":[{"delta":{"content":"示例大学 OK"}}]}\n\ndata: [DONE]\n\n'.encode("utf-8")
    frames = list(ConfirmedStream(httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, stream=httpx.ByteStream(ok))))
    assert "示例大学 OK".encode("utf-8") in frames[0]

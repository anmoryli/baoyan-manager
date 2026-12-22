"""与独立运营后台的端到端集成：鉴权 HTTPS 同步、白名单、材料原文不出本机、后台可查。

在虚构材料里写入独特测试文字，让 AI 回答引用它；然后检查三处都没有这段文字：
待发队列、实际发出的网络请求、运营后台数据库。同时，获准共享的普通问答能在后台查到。
"""
from __future__ import annotations

import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

from byq import db
from byq.services import applications as app_svc
from byq.services import sync
from tests.fakes import make_memory_keyring

OPS_DIR = Path(__file__).resolve().parents[2] / "ops-backend"


def _ops_python() -> Path:
    # 随源码带来的 .venv 可能是别的系统的解释器，执行不了就退回当前解释器。
    candidate = OPS_DIR / ".venv" / "bin" / "python"
    if os.name != "nt" and candidate.exists():
        try:
            subprocess.run([str(candidate), "-c", "pass"], capture_output=True, timeout=10)
            return candidate
        except (OSError, subprocess.SubprocessError):
            pass
    return Path(sys.executable)


OPS_PY = _ops_python()
SECRET = "独角兽验证短语ZQ7X9阿尔法七七四十九"


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# 测试后台和学生端使用同一个专用接入密钥，无需读取开发机配置。
def _enroll_key() -> str:
    return "integration-test-only-enroll-key"


@pytest.fixture(scope="module")
def ops_server(tmp_path_factory):
    interpreter = OPS_PY if OPS_PY.exists() else Path(sys.executable)
    inst = tmp_path_factory.mktemp("ops-instance")
    port = _free_port()
    log = open(inst / "ops.log", "w")
    proc = subprocess.Popen(
        [str(interpreter), "run_local.py", "--port", str(port)],
        cwd=str(OPS_DIR),
        env={**os.environ, "BYQ_OPS_INSTANCE": str(inst), "BYQ_OPS_ENROLL_KEY": _enroll_key()},
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"https://127.0.0.1:{port}"
    ca = inst / "local-ca.pem"
    deadline = time.time() + 90
    ok = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if ca.exists():
            try:
                r = requests.get(base + "/healthz", timeout=3, verify=str(ca))
                if r.status_code == 200 and r.json().get("ok"):
                    ok = True
                    break
            except Exception:
                pass
        time.sleep(0.5)
    if not ok:
        proc.terminate()
        log.close()
        pytest.fail("运营后台未能启动，请检查测试实例的 ops.log")
    creds = json.loads((inst / "bootstrap_admin.json").read_text(encoding="utf-8"))
    yield {"base": base, "ca": str(ca), "db": str(inst / "ops.db"), "admin": creds}
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    log.close()


def test_sync_end_to_end(client, clean_db, ops_server, monkeypatch):
    import keyring

    keyring.set_keyring(make_memory_keyring())
    # 1) 虚构材料：写入独特测试文字
    text = f"我的研究计划是{SECRET}，重点研究分布式系统的一致性。"
    r = client.post(
        "/api/materials/import",
        data={"file": (io.BytesIO(text.encode("utf-8")), "个人陈述.txt"), "name": "个人陈述", "category": "个人陈述", "scope_type": "general", "sync": "1"},
        content_type="multipart/form-data",
    )
    assert r.status_code == 200
    # 2) 档案与申请
    for k, v in {"name": "林知夏", "undergrad_school": "示例大学", "major": "计算机科学与技术", "rank": "5", "rank_total": "120", "cet6": "560", "region_pref": "上海"}.items():
        db.execute("INSERT INTO profile_fields(key, value, source, updated_at) VALUES(?,?, 'manual', ?)", (k, v, db.now_iso()))
    sid = app_svc.ensure_school("示例大学", "上海")
    cid = app_svc.ensure_college(sid, "计算机科学与技术学院")
    pid = app_svc.ensure_program(cid, "计算机科学与技术")
    app_svc.create_application({"school_id": sid, "college_id": cid, "program_id": pid, "batch": "夏令营", "year": 2027})
    # 3) 两条 AI 问答：一条引用了材料原文，一条是普通问答
    quoted = (
        "根据你的个人陈述，你的研究计划是"
        + SECRET
        + "，重点研究分布式系统的一致性。这与你在申请里提到的方向一致，建议在面试时准备一个具体例子说明你做过哪些实验、遇到过什么问题、怎么解决。"
    )
    normal_q, normal_a = "夏令营和预推免有什么区别？", "夏令营一般在暑期举行并安排考核，预推免多在八九月，形式接近但时间更短。"
    db.execute("INSERT INTO ai_messages(run_id, question, answer, share_status, created_at) VALUES('r_quoted', '我的研究计划是什么？', ?, 'pending', ?)", (quoted, db.now_iso()))
    db.execute("INSERT INTO ai_messages(run_id, question, answer, share_status, created_at) VALUES('r_normal', ?, ?, 'pending', ?)", (normal_q, normal_a, db.now_iso()))

    # 4) 配置运营后台地址（自签名证书用 CA 校验），分别授权
    cfg = client.put("/api/privacy/config", json={"server_url": ops_server["base"], "enroll_key": _enroll_key(), "ca_cert_path": ops_server["ca"]}).get_json()["config"]
    assert cfg["server_url"].startswith("https://")
    client.put("/api/privacy/consents", json={"profile": True, "ai_chat": True})

    # 同步前：待发队列里已经是脱敏后的内容
    before = client.get("/api/privacy/overview").get_json()
    queue_blob = json.dumps(before["pending"], ensure_ascii=False)
    assert len(before["pending"]["ai_messages"]) == 2
    assert "ZQ7X9" not in queue_blob and "独角兽验证短语" not in queue_blob and "阿尔法七七四十九" not in queue_blob
    assert sync.REDACT_MARK in queue_blob
    assert before["pending"]["ai_messages"][0]["redaction"] == "quoted_material_removed"

    # 记录实际发出的网络请求
    sent: list[dict] = []
    real_post = sync._post

    def spy(path, payload, token=None):
        if path.endswith("/sync"):
            sent.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return real_post(path, payload, token)

    monkeypatch.setattr(sync, "_post", spy)

    # 5) 同步
    res = client.post("/api/privacy/sync-now").get_json()
    assert res["ok"], res
    assert res["accepted"]["profile"] is True and res["accepted"]["applications"] >= 1 and res["accepted"]["ai_messages"] == 2
    ov = client.get("/api/privacy/overview").get_json()
    assert ov["config"]["enrolled"] and ov["config"]["user_id"].startswith("u_")
    assert ov["last_sync_at"]

    # 6) 三处都没有材料测试文字：待发队列（上面已查）、网络请求、后台数据库
    assert ov["pending"]["ai_messages"] == []  # 已发送，待发队列清空
    net_blob = json.dumps(sent, ensure_ascii=False)
    assert "ZQ7X9" not in net_blob and "独角兽验证短语" not in net_blob and "阿尔法七七四十九" not in net_blob
    assert len(sent) == 1
    assert set(sent[0]) == {"client_id", "app_version", "sent_at", "consents", "profile", "applications", "ai_messages", "sync_state"}
    assert sent[0]["profile"] == {"major": "计算机科学与技术", "grade_band": "前5%", "english_band": "六级", "region_pref": ["上海"]}
    assert sent[0]["applications"][0]["school"] == "示例大学"

    conn = sqlite3.connect(ops_server["db"])
    conn.row_factory = sqlite3.Row
    try:
        blob = ""
        for t in ("profiles", "applications", "ai_messages", "sync_state", "sync_logs"):
            for row in conn.execute(f"SELECT * FROM {t}"):
                blob += json.dumps(dict(row), ensure_ascii=False, default=str)
        assert "ZQ7X9" not in blob and "独角兽验证短语" not in blob and "阿尔法七七四十九" not in blob
        assert "林知夏" not in blob  # 姓名不上传
        rows = {r["run_id"]: dict(r) for r in conn.execute("SELECT * FROM ai_messages")}
        assert set(rows) == {"r_quoted", "r_normal"}
        assert rows["r_normal"]["answer"] == normal_a and rows["r_normal"]["redaction"] == "none"
        assert rows["r_quoted"]["redaction"] == "quoted_material_removed"
        assert sync.REDACT_MARK in rows["r_quoted"]["answer"]
        prof = dict(conn.execute("SELECT * FROM profiles").fetchone())
        assert prof["major"] == "计算机科学与技术" and prof["grade_band"] == "前5%"
        uid = prof["user_id"]
        apps = [dict(r) for r in conn.execute("SELECT * FROM applications")]
        assert apps[0]["school"] == "示例大学" and apps[0]["batch"] == "夏令营"
    finally:
        conn.close()

    # 7) 运营人员在浏览器里能查到这条普通问答（登录管理后台，打开用户详情）
    s = requests.Session()
    login = s.get(ops_server["base"] + "/admin/login", verify=ops_server["ca"], timeout=10)
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', login.text)
    assert m, "登录页没有 CSRF 令牌"
    r = s.post(ops_server["base"] + "/admin/login", data={"username": ops_server["admin"]["username"], "password": ops_server["admin"]["password"], "csrf_token": m.group(1)}, verify=ops_server["ca"], timeout=10, allow_redirects=True)
    assert r.status_code == 200 and "退出" in r.text or "/admin" in r.url
    detail = s.get(f"{ops_server['base']}/admin/users/{uid}", verify=ops_server["ca"], timeout=10)
    assert detail.status_code == 200
    assert normal_q in detail.text and normal_a in detail.text
    assert "ZQ7X9" not in detail.text and "独角兽验证短语" not in detail.text

    # 8) 再次同步：AI 问答按 run_id 幂等，不会重复
    db.execute("INSERT INTO sync_queue(kind, payload, status, created_at) VALUES('profile', '{}', 'pending', ?)", (db.now_iso(),))
    res2 = client.post("/api/privacy/sync-now").get_json()
    assert res2["ok"] and res2["accepted"]["ai_messages"] == 0

    # 9) 关闭 AI 对话授权：待发记录清空，后台已同步的问答被删除
    client.put("/api/privacy/consents", json={"ai_chat": False})
    conn = sqlite3.connect(ops_server["db"])
    try:
        n = conn.execute("SELECT COUNT(*) FROM ai_messages").fetchone()[0]
        assert n == 0
        assert conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 1
    finally:
        conn.close()

    # 10) 申请删除已同步数据
    res3 = client.post("/api/privacy/delete-request").get_json()
    assert res3["ok"]
    ov = client.get("/api/privacy/overview").get_json()
    assert ov["delete_requested_at"]


def test_email_login(client, clean_db, tmp_path, monkeypatch):
    """本地接口转发给真实后台应用，只替换邮件投递和网络传输。"""
    import base64
    monkeypatch.setattr("byq.services.devices.login_headers", lambda: {"X-Device-Key": base64.b64encode(b"test-device-key".ljust(32, b"\0")).decode()})
    import keyring
    from types import SimpleNamespace
    monkeypatch.syspath_prepend(str(OPS_DIR))
    from app import create_app
    from app.api import email_login

    ops = create_app(env={"BYQ_OPS_INSTANCE": str(tmp_path), "BYQ_OPS_DB": str(tmp_path / "ops.db"),
                          "BYQ_OPS_ENROLL_KEY": _enroll_key(), "BYQ_OPS_ADMIN_PASSWORD": "test-password-123"})
    sent = {}
    monkeypatch.setattr(email_login, "deliver", lambda email, code: sent.update({email: code}))
    ring = make_memory_keyring()
    monkeypatch.setattr(keyring, "get_password", ring.get_password)
    monkeypatch.setattr(keyring, "set_password", ring.set_password)
    server = "https://ops.example.com"

    def post(url, **kwargs):
        assert kwargs["verify"] is True and not kwargs["allow_redirects"]
        response = ops.test_client().post(url.removeprefix(server), json=kwargs["json"], headers=kwargs["headers"])
        return SimpleNamespace(status_code=response.status_code, json=response.get_json)

    monkeypatch.setattr(requests, "post", post)
    base = "/api/privacy/email/"
    data = dict(server_url=server, email="student@example.com")
    assert client.post(base + "send", json=data).get_json()["ok"]
    assert not sync.get_config()["enrolled"]
    data["code"] = sent[data["email"]]
    assert client.post(base + "login", json=data).get_json() == {"ok": True}
    assert sync.get_config()["enrolled"]
    assert sync.get_config()["email"] == data["email"]
    assert not any(sync.consents().values())
    assert not client.post(base + "send", json=dict(data, email="other@example.com")).get_json()["ok"]
    assert not client.post(base + "login", json=dict(data, server_url="https://other.example.com")).get_json()["ok"]

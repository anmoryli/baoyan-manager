"""用真实回环 HTTP 和 SSE 测试模型与工具，测试不会访问公网。"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import pytest

from byq import db
from byq.services import assistant_tools, model_profiles
from tests.test_mcp_client import endpoint, enable


@pytest.fixture
def local_model(client, clean_db):
    owner = uuid4().hex
    db.set_setting("ops_user_id", owner)
    requests = []
    wait = threading.Event()

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            extracting = "长期记忆意图判断" in body["messages"][0]["content"]
            if not extracting:
                requests.append((self.headers, body))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def frame(**delta):
                data = json.dumps({"choices": [{"delta": delta}]})
                self.wfile.write(f"data: {data}\n\n".encode())
                self.wfile.flush()

            if extracting:
                frame(content='{"facts":[]}')
            elif "查跨年日程" in body["messages"][-1]["content"] and len(body["messages"])==2:
                args = json.dumps(dict(source="日程",start="2026-12-31",days=1))
                if body.get("tools"):
                    frame(tool_calls=[dict(index=0,id="schedule",function=dict(name="lookup_student_records",arguments=args))])
                else:
                    frame(content="BYQ_")
                    frame(content="QUERY "+args)
            elif "跨年复习" in body["messages"][-1]["content"]:
                frame(content="2026-12-31、2026-12-3")
                # 跨过流式刷新的间隔，方便在点停止前读到第二段。
                time.sleep(.2)
                frame(content="2、2026-12-33、2027年2月29日、2028-02-29")
                if "暂停" in body["messages"][-1]["content"]:
                    wait.wait(6)
            elif body.get("tools") and len(body["messages"]) == 2:
                # 只有外部 MCP 工具才在这里自动调用；本机工具由专门用例驱动，避免普通问题被塞进工具确认。
                mcp = [t for t in body["tools"] if t["function"]["name"].startswith("mcp_")]
                if mcp:
                    name = mcp[0]["function"]["name"]
                    frame(tool_calls=[dict(index=0, id="test", function=dict(name=name, arguments='{"q":"'))])
                    frame(tool_calls=[dict(index=0, function=dict(arguments='目录"}'))])
                else:
                    frame(content="已收到")
            else:
                frame(content="已收到")
                if "暂停" in body["messages"][-1]["content"]:
                    wait.wait(6)
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/v1"
        item = client.post("/api/models", json=dict(name="本机", model="demo", base_url=base, mode="native")).json["item"]
        client.post("/api/models/select", json={"id": item["id"]})
        try:
            yield owner, requests
        finally:
            wait.set()
            server.shutdown()


def prepare(client, role="学业分析", question="绩点", **kwargs):
    result = client.post("/api/assistant/preview", json=dict(role=role, question=question, **kwargs))
    assert result.status_code == 200, result.json
    return dict(result.json["preview"], consent=True)


def send(client, **kwargs):
    result = client.post("/api/assistant/runs", json=prepare(client, **kwargs))
    assert result.status_code == 200, result.json
    return "/api/assistant/runs/" + result.json["id"]


def until(client, path, condition=lambda row: row["status"] not in ("running","stopping")):
    for _ in range(800):
        result = client.get(path).json
        if condition(result):
            return result
        time.sleep(.025)
    pytest.fail(str(result))


def test_model_switch_and_memory(client, local_model):
    owner, received = local_model
    client.post("/api/memory", json=dict(title="绩点目标", content="希望达到 3.75", confirmed=True))
    for role in ("学业分析", "保研定位", "成长助手"):
        assert "3.75" in prepare(client, role, memory=True)["text"]
    assert "3.75" not in prepare(client, "心理支持")["text"]
    assert client.post("/api/assistant/preview", json=dict(role="心理支持", question="你好", tools=["个人档案"])).status_code == 403
    row = until(client, send(client, memory=True))
    assert row["answer"] == "已收到" and not received[0][0].get("Authorization")
    assert "3.75" in received[0][1]["messages"][-1]["content"]
    assert "已收到" in prepare(client, thread=row["thread"])["text"]
    db.set_setting("ops_user_id", "other")
    assert not client.get("/api/assistant").json["items"]
    assert client.get("/api/assistant/runs/" + row["id"]).status_code == 404
    assert client.get("/api/models").json["selected"] == "default"


def test_plain_chat_never_sends_tools(client, clean_db):
    """普通聊天模式不能给上游发 tools，否则不支持 function calling 的模型会直接回 400。"""
    owner = uuid4().hex
    db.set_setting("ops_user_id", owner)
    requests = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            # 记忆提取走的是同一套传输层，但它本身就该是普通消息。
            if "长期记忆意图判断" not in body["messages"][0]["content"]:
                requests.append(body)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            data = json.dumps({"choices": [{"delta": {"content": "已收到"}}]})
            self.wfile.write(f"data: {data}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        item = client.post("/api/models", json=dict(
            name="普通", model="demo",
            base_url=f"http://127.0.0.1:{server.server_port}/v1", mode="json_local")).json["item"]
        client.post("/api/models/select", json={"id": item["id"]})
        try:
            row = until(client, send(client, question="你好"))
        finally:
            server.shutdown()

    assert row["answer"] == "已收到"
    assert requests and all("tools" not in body for body in requests)


def test_cancel_during_stream(client, local_model):
    path = send(client, question="暂停")
    until(client, path, lambda r: bool(r["answer"]))
    assert client.post(path, json={"stop": True}).status_code == 200
    row = until(client, path)
    assert row["status"] == "cancelled" and row["answer"] == "已收到"
    assert until(client, send(client))["status"] == "done"


def direct(client, role, question, **kwargs):
    result = client.post("/api/assistant/runs", json=dict(direct=True, role=role, question=question, **kwargs))
    assert result.status_code == 200, result.json
    return "/api/assistant/runs/" + result.json["id"]


def test_greeting_and_context(client, local_model):
    _, received = local_model
    row = until(client,direct(client,"综合规划","你好"))
    assert row["status"]=="done" and row["answer"]=="你好！今天想聊点什么？"
    assert not received
    until(client,direct(client,"综合规划","你好，什么是推免？",thread=row["thread"]))
    messages = received[-1][1]["messages"]
    assert "什么是推免" in messages[1]["content"]
    assert all(word not in str(messages) for word in ("阶段任务","申请进展","任务|标题"))


def test_dates_in_stream_and_history(client,local_model):
    for pause in ("","暂停"):
        path = direct(client,"综合规划","帮我安排跨年复习计划"+pause)
        if pause:
            live = until(client,path,lambda r:"2028-02-29" in r["answer"])
            assert live["status"]=="running" and "2026-12-32" not in live["answer"]
            client.post(path,json={"stop":True})
        row = until(client,path)
        assert row["status"]==("cancelled" if pause else "done")
        assert row["answer"]=="2026-12-31、日期待核实、日期待核实、日期待核实、2028-02-29"
        assert not any("查询日程" in s for s in row["trace"])


@pytest.mark.parametrize("mode",["native","json_local"])
def test_scoped_lookup(client,local_model,monkeypatch,mode):
    from byq.services import assistant_runtime
    owner,received = local_model
    cfg = assistant_runtime._model(owner,"")
    monkeypatch.setattr(assistant_runtime,"_model",lambda *a:dict(cfg,mode=mode))
    for title,due in [("当天面试","2026-12-31"),("次日答辩","2027-01-01"),("默认任务模板",None)]:
        db.execute("INSERT INTO tasks(stage,title,due_date,created_at) VALUES('测试',?,?,?)",(title,due,db.now_iso()))
    row = until(client,direct(client,"综合规划","查跨年日程"))
    assert row["status"]=="done" and row["answer"]=="已收到"
    assert len(received)==2
    assert "当天面试" not in str(received[0][1])
    result = str(received[1][1]["messages"][-1])
    assert "当天面试" in result and "次日答辩" not in result and "默认任务模板" not in result
    assert "查询日程 · 1 条" in row["trace"]


def test_plain_lookup_sequence(client,local_model,monkeypatch):
    from byq.services import assistant_runtime, assistant_stream
    owner,_ = local_model
    cfg = assistant_runtime._model(owner,"")
    monkeypatch.setattr(assistant_runtime,"_model",lambda *a:dict(cfg,mode="json_local"))
    prompts = []
    async def complete(cfg,messages,tools,token):
        if "长期记忆意图判断" in messages[0]["content"]:
            token('{"facts":[]}')
            return []
        prompts.append(messages[-1]["content"])
        if len(prompts)<=2:
            token("BYQ_")
            token("QUERY "+json.dumps({"source":["日程","申请"][len(prompts)-1]}))
        else:
            token("已核对两项")
        return []
    monkeypatch.setattr(assistant_stream,"complete",complete)
    row = until(client,direct(client,"综合规划","对照我这周的日程和在办申请"))
    assert row["answer"]=="已核对两项"
    assert [s.split(" · ")[0] for s in row["trace"] if s.startswith("查询")]==["查询日程","查询申请"]


@pytest.mark.parametrize("args",[
    dict(source="申请",days=1),dict(source="记忆",keyword="比赛"),
    dict(source="日程",start=False),dict(source="日程",start=""),
])
def test_query_cannot_silently_widen_scope(client,args):
    with pytest.raises(ValueError):
        assistant_tools.lookup("test-local","查比赛",args)


def test_query_limit_is_visible(client, local_model):
    _,received = local_model
    for i in range(13):
        db.execute("INSERT INTO tasks(stage,title,due_date,created_at) VALUES('测试',?,'2026-12-31',?)",
                   (f"面试{i:02}",db.now_iso()))
    row = until(client,direct(client,"综合规划","查跨年日程"))
    result = json.loads(received[-1][1]["messages"][-1]["content"])
    assert result["还有更多"] and len(result["记录"])==12
    assert "面试12" not in str(received)
    assert "查询日程 · 12 条（还有更多）" in row["trace"]


def test_batch_read_limit(client,local_model,monkeypatch):
    from byq.services import assistant_stream
    async def batch(*args):
        return [dict(id=str(i),function=dict(name="lookup_student_records",arguments='{"source":"申请"}'))
                for i in range(5)]
    monkeypatch.setattr(assistant_stream,"complete",batch)
    row = until(client,direct(client,"综合规划","对照几个院系的申请"))
    assert row["status"]=="failed" and "最多查询四次" in row["error"]
    assert not any(s.startswith("查询申请") for s in row["trace"])


def test_direct_memory_and_privacy(client, local_model):
    _, received = local_model
    row = until(client, direct(client, "学业分析", "我的目标绩点3.87", text="伪造正文"))
    assert row["status"] == "done" and "学业测算" in row["trace"]
    assert "伪造正文" not in received[-1][1]["messages"][1]["content"]
    row = until(client, direct(client, "保研定位", "绩点还差多少"))
    assert "记忆 · 目标绩点" in row["trace"]
    assert "3.87" in received[-1][1]["messages"][1]["content"]
    row = until(client, direct(client, "心理支持", "我的绩点是3.15", memory=True, select="个人档案"))
    assert row["trace"] == []
    assert received[-1][1]["messages"][1]["content"] == "我的绩点是3.15"
    assert [r["content"] for r in client.get("/api/memory").json["items"]] == ["3.87"]


def test_direct_tools_still_need_approval(client, local_model, endpoint):
    owner, _ = local_model
    url, _, called, _ = endpoint
    enable(owner, url)
    path = direct(client, "竞赛规划", "有什么竞赛")
    pending = until(client, path, lambda row: row.get("pending"))["pending"]
    assert not called.is_set()
    assert client.post(path, json=dict(ticket=pending["ticket"], approved=False)).status_code == 200
    assert until(client, path)["status"] == "done" and not called.is_set()


def test_tool_consent(client, local_model, endpoint):
    owner, received = local_model
    url, _, called, _ = endpoint
    enable(owner, url)
    path = send(client, mcp=True)
    req = until(client, path, lambda t: t.get("pending"))["pending"]
    assert not called.is_set() and req["arguments"] == {"q": "目录"}
    assert client.post(path, json=dict(ticket="other", approved=True)).status_code == 409
    assert client.post(path, json=dict(ticket=req["ticket"], approved=True)).status_code == 200
    assert until(client, path)["status"] == "done"
    assert called.is_set() and "竞赛" in received[-1][1]["messages"][-1]["content"]


def test_stop_during_permission_request(client, local_model, endpoint):
    owner, _ = local_model
    url, _, called, _ = endpoint
    enable(owner, url)
    path = send(client, mcp=True)
    req = until(client, path, lambda t: t.get("pending"))["pending"]
    assert client.post(path, json={"stop": True}).status_code == 200
    assert until(client, path)["status"] == "cancelled"
    assert client.post(path, json=dict(ticket=req["ticket"], approved=True)).status_code == 404
    assert not called.is_set()


def test_role_previews(client, local_model):
    roles = client.get("/api/assistant").json["roles"]
    for role, tools in roles.items():
        data = prepare(client, role=role, tools=tools)
        assert data["sources"] == tools
    _, received = local_model
    assert not received


def test_model_credentials_and_revocation(client, local_model, monkeypatch):
    owner, _ = local_model
    secrets = {}

    def credential(action, user, item, secret=""):
        if action == "set":
            secrets[item["id"]] = secret
        if action == "delete":
            secrets.pop(item["id"], None)
        return secrets.get(item["id"])

    monkeypatch.setattr(model_profiles, "_credential", credential)
    info = dict(name="云模型", model="cloud", api_key="fake-key", base_url="http://example.org/v1")
    assert client.post("/api/models", json=info).status_code == 400
    data = client.post("/api/models", json=dict(info, base_url="https://example.org/v1")).json
    key = data["item"]["id"]
    assert model_profiles.resolve(owner, key)["api_key"] == "fake-key"
    assert "fake-key" not in str(client.get("/api/models").json)
    assert client.delete("/api/models/" + key).status_code == 200 and not secrets


def test_direct_linked_record_scope(client, local_model):
    from byq import db
    _, received = local_model
    # 业务页只传记录编号。模型可看到课程信息，附件路径和联系方式留在本机。
    course = {"kind": "course", "title": "离散数学", "data": {
        "credit": 2, "score": 89, "contact": "private-contact", "attachment": "private-file"}}
    record = client.post("/api/growth", json={"items": [course]}).json["items"][0]
    key = str(record["id"])
    row = until(client, direct(client, "综合规划", "帮我排复习计划", select=key))
    text = received[-1][1]["messages"][1]["content"]
    assert "当前记录" in row["trace"] and "离散数学" in text and "89" in text
    assert "private-contact" not in text and "private-file" not in text
    with pytest.raises(ValueError, match="记录已失效"):
        assistant_tools.selected("another-account", key)


def test_queue_at_tool_boundary(client, local_model, endpoint):
    owner, requests = local_model
    enable(owner, endpoint[0])
    path = direct(client, "竞赛规划", "帮忙筛选")
    req = until(client, path, lambda t: t.get("pending"))["pending"]
    for data in ({"steer": "限本周"}, {"followup": "整理成表格"}):
        assert client.post(path, json=data).status_code == 200
    client.post(path, json=dict(ticket=req["ticket"], approved=False))
    first = until(client, path)
    assert first["steered"] == ["限本周"] and first["metrics"]["injected"] == 1
    assert first["next_id"]
    second = "/api/assistant/runs/" + first["next_id"]
    until(client, second, lambda t: t.get("pending"))
    assert client.post(second, json={"followup": "稍后核实学校"}).status_code == 200
    client.post(second, json={"stop": True})
    stopped = until(client, second)
    assert stopped["thread"] == first["thread"]
    assert stopped["metrics"]["ack"] == 1
    assert not stopped["next_id"] and stopped["queued"]["followup"] == ["稍后核实学校"]
    assert any("未提交" in line for line in stopped["trace"])
    assert requests[-1][1]["messages"][-1]["content"].count("限本周") == 1
    assert "整理成表格" in requests[-1][1]["messages"][-1]["content"]


def test_recover_interrupted_batch(clean_db):
    from byq.services import assistant_runtime as runtime

    # 模拟工具一已发出、工具二还没开始时程序退出。
    key = uuid4().hex
    state = {"calls": [{"name": "查询", "sent": True, "index": 0}, {"name": "提交"}]}
    db.execute("""INSERT INTO assistant_turns(id,owner,thread,role,question,model,status,trace,created_at,runtime)
                  VALUES(?,?,?,?,?,?,'stopping',?,?,?)""",
               (key, key, key, "学业分析", "进度", "demo", db.jdumps(["查询 · 正在调用"]),
                db.now_iso(), db.jdumps(state)))
    runtime.init_db()
    runtime.init_db()
    row = runtime.detail(key, key)
    assert row["status"] == "cancelled"
    assert row["trace"] == ["查询 · 已发出，结果未知", "提交 · 未提交"]


def fake_complete(*steps):
    """按顺序返回工具调用或文本；记忆提取统一返回空。"""
    seq = iter(steps)

    async def complete(cfg, messages, tools, token):
        if "长期记忆意图判断" in messages[0]["content"]:
            token('{"facts":[]}')
            return []
        step = next(seq, None)
        if step is None:
            token("已收到")
            return []
        if isinstance(step, str):
            token(step)
            return []
        name, args = step
        return [dict(id=uuid4().hex, type="function",
                     function=dict(name=name, arguments=json.dumps(args, ensure_ascii=False)))]
    return complete


def test_local_tools_delivered(client, local_model):
    # 本机工具要随模型请求下发，模型才看得见。
    _, received = local_model
    row = until(client, direct(client, "综合规划", "你好，什么是推免？"))
    assert row["status"] == "done"
    names = {t["function"]["name"] for t in received[-1][1]["tools"]}
    assert {"get_grades", "get_rank", "get_application_progress", "get_profile_status"} <= names


def test_local_readonly_tool(client, local_model, monkeypatch):
    from byq.services import assistant_stream
    owner, _ = local_model
    client.post("/api/growth", json={"items": [{"kind": "course", "title": "高等数学", "data": {"name": "高等数学", "credit": 4, "score": 90, "gpa": 4.0}}]})
    monkeypatch.setattr(assistant_stream, "complete", fake_complete(("get_grades", {})))
    row = until(client, direct(client, "学业分析", "我的学业情况怎么样"))
    assert row["status"] == "done" and row["answer"] == "已收到"
    assert "查询成绩 · 已完成" in row["trace"]


def test_local_tool_results(client, clean_db, monkeypatch):
    from byq.services import assistant_local, profile_extract
    db.set_setting("ops_user_id", "local-user")
    client.post("/api/growth", json={"items": [{"kind": "course", "title": "高等数学", "data": {"name": "高等数学", "credit": 4, "score": 90, "gpa": 4.0}}]})
    monkeypatch.setattr(profile_extract, "profile", lambda: {
        "undergrad_school": "示例大学", "major": "计算机", "rank": "2", "rank_total": "100",
        "grad_year": "2027", "qualification": "", "gpa": ""})
    grades = assistant_local.run("local-user", "学业分析", "get_grades", {})
    assert grades["gpa"] is not None
    assert assistant_local.run("local-user", "综合规划", "get_rank", {})["排名比例"] == 2.0
    assert "推免资格" in assistant_local.run("local-user", "综合规划", "get_profile_status", {})["待补充"]
    with pytest.raises(PermissionError):
        assistant_local.run("local-user", "心理支持", "get_grades", {})


def test_local_tool_budget(client, local_model, monkeypatch):
    from byq.services import assistant_stream

    async def batch(*args):
        return [dict(id=str(i), function=dict(name="get_grades", arguments="{}")) for i in range(5)]

    monkeypatch.setattr(assistant_stream, "complete", batch)
    row = until(client, direct(client, "学业分析", "我的成绩"))
    assert row["status"] == "failed" and "最多查询四次" in row["error"]


def test_local_policy_tool(client, clean_db, monkeypatch):
    from byq.services import assistant_local, official_lookup, profile_extract
    db.set_setting("ops_user_id", "policy-user")
    monkeypatch.setattr(profile_extract, "profile", lambda: {"undergrad_school": "西南民族大学", "major": "计算机"})

    def search(school, **kw):
        assert kw["purpose"] == "policy"
        return [dict(school="西南民族大学", title="推免细则", url="https://x.edu.cn",
                     year=2026, stage="预推免", text="必修课程成绩全部合格。")]

    monkeypatch.setattr(official_lookup, "search", search)
    result = assistant_local.run("policy-user", "综合规划", "get_policy", {})
    assert result["学校"] == "西南民族大学" and result["通知"][0]["原文"]


def test_local_positioning_tool(client, clean_db, monkeypatch):
    from byq.services import assistant_local, conditions, notices, official_lookup, positioning, profile_extract
    db.set_setting("ops_user_id", "pos-user")
    notice = dict(school="示例大学", title="示例大学接收推免生公告", url="https://example.edu.cn",
                  year=2027, verified=True, apply_end="2099-09-30", stage="预推免",
                  text="专业排名前10%。", is_aggregator=False)
    monkeypatch.setattr(profile_extract, "profile", lambda: {
        "major": "计算机", "rank": "2", "rank_total": "100", "undergrad_school": "示例大学"})
    monkeypatch.setattr(notices, "search", lambda *a, **kw: {"items": [notice]})
    monkeypatch.setattr(official_lookup, "_matches", lambda *a: True)
    monkeypatch.setattr(official_lookup, "_official", lambda *a: True)
    monkeypatch.setattr(official_lookup, "verify", lambda n, cancel=None: n)
    monkeypatch.setattr(conditions, "compare", lambda *a, **kw: {
        "status": "符合硬性条件", "summary": "ok", "missing_evidence": []})
    monkeypatch.setattr(positioning, "assess", lambda *a, **kw: ("冲刺", "原因"))
    result = assistant_local.run("pos-user", "保研定位", "get_positioning", {})
    assert result["候选"][0]["学校"] == "示例大学"


def test_local_match_tool(client, clean_db, monkeypatch):
    from byq.services import assistant_local, official_lookup
    db.set_setting("ops_user_id", "match-user")
    notice = dict(school="示例大学", college="计算机学院", title="通知", url="https://example.edu.cn",
                  year=2027, verified=True, stage="预推免", materials=["个人简历"], text="")
    monkeypatch.setattr(official_lookup, "search", lambda *a, **kw: [notice])
    result = assistant_local.run("match-user", "综合规划", "match_materials", {"school": "示例大学"})
    assert result["依据"] == "通知" and result["缺项"] == ["简历"] and result["草稿"]


def _prepare_export(client, local_model, monkeypatch, tmp_path):
    from byq.services import assistant_stream, official_lookup, materials
    from tests.conftest import make_pdf
    path = tmp_path / "简历.pdf"
    make_pdf(path, ["cv"])
    materials.import_material(path, path.name, category="简历", scope_type="general", sync=True)
    notice = dict(school="示例大学", college="计算机学院", title="通知", url="https://example.edu.cn",
                  year=2027, verified=True, stage="预推免", materials=["个人简历"], text="")
    monkeypatch.setattr(official_lookup, "search", lambda *a, **kw: [notice])
    monkeypatch.setattr(assistant_stream, "complete",
                        fake_complete(("export_materials", {"school": "示例大学"})))
    return direct(client, "综合规划", "示例大学怎么样")


def test_export_confirmation_reject(client, local_model, monkeypatch, tmp_path):
    run = _prepare_export(client, local_model, monkeypatch, tmp_path)
    pending = until(client, run, lambda r: r.get("pending"))["pending"]
    assert pending["server"] == "本机" and pending["tool"] == "合并导出"
    assert client.post(run, json=dict(ticket=pending["ticket"], approved=False)).status_code == 200
    row = until(client, run)
    assert row["status"] == "done" and not row.get("workflow")
    assert client.get(run + "/pdf").status_code == 404


def test_export_confirmation_approve(client, local_model, monkeypatch, tmp_path):
    run = _prepare_export(client, local_model, monkeypatch, tmp_path)
    pending = until(client, run, lambda r: r.get("pending"))["pending"]
    assert client.post(run, json=dict(ticket=pending["ticket"], approved=True)).status_code == 200
    row = until(client, run)
    assert row["workflow"]["pdf"] and row["workflow"]["pages"] == 1
    assert client.get(run + "/pdf").status_code == 200


def test_memory_write_confirmation(client, local_model, monkeypatch):
    from byq.services import assistant_stream, memory
    owner, _ = local_model
    monkeypatch.setattr(assistant_stream, "complete",
                        fake_complete(("memory_write", {"text": "目标绩点3.8"})))
    run = direct(client, "综合规划", "我的目标绩点是3.8")
    pending = until(client, run, lambda r: r.get("pending"))["pending"]
    assert pending["server"] == "本机" and pending["tool"] == "记忆写入"
    assert client.post(run, json=dict(ticket=pending["ticket"], approved=False)).status_code == 200
    row = until(client, run)
    assert row["status"] == "done"
    # 自动提取是另一条路，这里只验证模型主动发起的写入被拒绝。
    assert "记忆写入 · 已拒绝或超时" in row["trace"]


def test_memory_write_approved(client, local_model, monkeypatch):
    from byq.services import assistant_stream, memory
    owner, _ = local_model

    async def complete(cfg, messages, tools, token):
        if "长期记忆意图判断" in messages[0]["content"]:
            token('{"facts":[{"title":"目标绩点","content":"3.8","kind":"preference",'
                  '"explicit":true,"importance":1,"quote":"我的目标绩点是3.8"}]}')
            return []
        if not any(m.get("role") == "tool" for m in messages):
            return [dict(id="m1", type="function",
                         function=dict(name="memory_write", arguments='{"text":"目标绩点3.8"}'))]
        token("已收到")
        return []

    monkeypatch.setattr(assistant_stream, "complete", complete)
    run = direct(client, "综合规划", "我的目标绩点是3.8")
    pending = until(client, run, lambda r: r.get("pending"))["pending"]
    assert client.post(run, json=dict(ticket=pending["ticket"], approved=True)).status_code == 200
    assert until(client, run)["status"] == "done"
    assert [r["content"] for r in memory.search(owner, enabled_only=True)] == ["3.8"]

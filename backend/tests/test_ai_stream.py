"""全流程 AI 助手的流式事件：工具开始/进度/完成、正文增量、取消、断线重连。

用 OpenAI 兼容的假模型接口（tests/fakes.FakeLlm）与本机官方网页，验证：
- 工具尚未结束就能收到开始事件；整段回答未完成时能读到部分正文；
- 事件带运行 ID 与序号，重连后从断点继续且不重复；
- 取消后任务停止，已完成的结果保留。
"""
from __future__ import annotations

import json
import time
from typing import Callable

import pytest

from byq import db
from byq.services import agent
from tests.fakes import FakeLlm, OfficialPage

NOTICE_HTML = """<html><body><div class="content">
<h1>示例大学计算机科学与技术学院2027年接收推免生通知</h1>
<p>一、申请条件</p><p>1. 申请者须为应届本科毕业生。</p><p>2. 专业排名前20%。</p><p>3. 英语六级425分以上。</p>
<p>二、申请材料</p><p>1. 成绩单</p><p>2. 排名证明</p><p>3. 个人陈述</p>
<p>三、报名时间</p><p>报名时间：2027年9月5日至9月20日。</p>
<p>报名入口：<a href="https://example.edu.cn/apply">在线报名</a></p>
</div></body></html>"""


@pytest.fixture()
def ai_env(app, clean_db, monkeypatch):
    page = OfficialPage(NOTICE_HTML, delay=1.2)
    llm = FakeLlm(answer="根据你的档案，建议优先考虑示例大学计算机科学与技术学院：你的排名和六级成绩都满足官网明文条件。下一步是在截止前准备好成绩单、排名证明和个人陈述。")
    monkeypatch.setenv("BYQ_AI_BASE_URL", llm.base_url)
    monkeypatch.setenv("BYQ_AI_API_KEY", "test-key")
    monkeypatch.setenv("BYQ_AI_MODEL", "fake-model")
    agent._agent_cache.clear()
    db.execute(
        """INSERT INTO notices(url, title, school, college, program, year, category, stage, region, disciplines, published_at,
           apply_start, apply_end, deadline_time_note, conditions, materials, entry_url, raw_text, summary, content_hash, fetched_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (page.url, "示例大学计算机科学与技术学院2027年接收推免生通知", "示例大学", "计算机科学与技术学院", "计算机科学与技术", 2027, "预推免", "预推免", "上海",
         db.jdumps(["计算机科学与技术"]), "2026-12-01", "2027-09-05", "2027-09-20", "官网未注明", db.jdumps(["申请者须为应届本科毕业生", "专业排名前20%", "英语六级425分以上"]),
         db.jdumps(["成绩单", "排名证明", "个人陈述"]), "", "", "", "old-hash", db.now_iso()),
    )
    for k, v in {"name": "林知夏", "undergrad_school": "示例大学", "major": "计算机科学与技术", "rank": "5", "rank_total": "120", "cet6": "560",
                 "qualification": "已确定具备", "region_pref": "上海"}.items():
        db.execute("INSERT INTO profile_fields(key, value, source, updated_at) VALUES(?,?, 'manual', ?)", (k, v, db.now_iso()))
    yield page, llm
    page.stop()
    llm.stop()
    agent._agent_cache.clear()


def read_events(client, run_id: str, after: int = 0, stop_when: Callable[[dict], bool] | None = None) -> list[dict]:
    """读取 SSE 流；stop_when 返回 True 时提前断开（模拟客户端断线）。"""
    resp = client.get(f"/api/ai/runs/{run_id}/stream?after={after}", buffered=False)
    events: list[dict] = []
    cur: dict = {}
    for chunk in resp.response:
        for line in chunk.decode("utf-8").split("\n"):
            if line.startswith("id: "):
                cur["id"] = int(line[4:])
            elif line.startswith("event: "):
                cur["event"] = line[7:]
            elif line.startswith("data: "):
                cur["data"] = json.loads(line[6:])
                events.append(cur)
                done = cur.get("event") == "run_done"
                hit = stop_when is not None and stop_when(cur)
                cur = {}
                if hit and not done:
                    resp.close()
                    return events
    resp.close()
    return events


def test_positioning_run_streams_tools_and_answer(client, ai_env):
    page, llm = ai_env
    r = client.post("/api/ai/runs", json={"kind": "定位"})
    assert r.status_code == 200, r.get_json()
    run_id = r.get_json()["run_id"]

    # 1) 工具尚未结束，就能收到“正在核对…”的开始事件
    first = read_events(client, run_id, stop_when=lambda e: e["event"] == "tool_start" and e["data"]["name"] == "verify_official_source")
    start = first[-1]
    assert start["data"]["title"].startswith("正在核对示例大学计算机科学与技术学院招生简章原文")
    assert start["data"]["run_id"] == run_id and start["data"]["seq"] == start["id"]
    assert not page.responding.is_set()  # 直接检查网页是否已开始响应，排除模型冷启动耗时。
    assert not any(e["event"] == "tool_done" and e["data"]["tool_call_id"] == start["data"]["tool_call_id"] for e in first)

    # 2) 断线重连：从最后收到的序号继续，不重复
    rest = read_events(client, run_id, after=start["id"])
    events = first + rest
    ids = [e["id"] for e in events]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(e["data"]["run_id"] == run_id for e in events)
    types = [e["event"] for e in events]
    assert types[0] == "run_start" and types[-1] == "run_done"
    assert events[-1]["data"]["status"] == "done"

    # 3) 每个工具都有开始、进度和完成，且顺序正确
    for name in ("read_profile", "search_local_notices", "compare_requirements", "verify_official_source", "save_recommendation"):
        starts = [i for i, e in enumerate(events) if e["event"] == "tool_start" and e["data"]["name"] == name]
        assert starts, name
        tcid = events[starts[0]]["data"]["tool_call_id"]
        dones = [i for i, e in enumerate(events) if e["event"] == "tool_done" and e["data"]["tool_call_id"] == tcid]
        assert dones and dones[0] > starts[0], name
        assert events[dones[0]]["data"]["elapsed_ms"] >= 0
    progress = [e for e in events if e["event"] == "tool_progress"]
    assert progress and any("原文链接" in e["data"]["message"] for e in progress)

    # 4) 核对工具返回真实来源与摘要
    verify_done = next(e for e in events if e["event"] == "tool_done" and e["data"]["name"] == "verify_official_source")
    assert "已核对原文" in verify_done["data"]["summary"]
    src = verify_done["data"]["sources"][0]
    assert src["verified_live"] is True and src["url"] == page.url and src["year"] == 2027

    # 5) 正文增量在回答完成前到达
    token_idx = [i for i, e in enumerate(events) if e["event"] == "token"]
    assert token_idx and max(token_idx) < len(events) - 1
    answer = "".join(e["data"]["delta"] for e in events if e["event"] == "token")
    assert "示例大学" in answer
    assert len(llm.calls) >= 2  # 先工具调用，再最终回答

    # 6) 建议：官网明文条件来自原文解析；AI 判断单独标注；证据不足的标“待核实”
    rec = next(e for e in events if e["event"] == "recommendations")["data"]["items"]
    factual = next(x for x in rec if x["school"] == "示例大学")
    conds = {c["requirement"]: c for c in factual["hard_conditions"]}
    assert conds["专业排名前 20%"]["met"] is True and conds["专业排名前 20%"]["kind"] == "官网明文"
    assert conds["英语六级 ≥ 425"]["met"] is True
    assert factual["sources"][0]["verified_live"] is True
    assert factual["status"] == "符合硬性条件"
    assert factual["match_reasons"][0]["kind"] == "投递建议"
    assert all(x["school"] != "浙江大学" for x in rec)

    # 7) 运行详情与历史可回放；可从建议直接建立申请
    detail = client.get(f"/api/ai/runs/{run_id}").get_json()
    assert detail["run"]["status"] == "done" and detail["run"]["answer"] == answer
    assert len(detail["events"]) == len(events)
    rec_id = next(x["id"] for x in client.get(f"/api/ai/recommendations?run_id={run_id}").get_json()["items"] if x["school"] == "示例大学")
    made = client.post(f"/api/ai/recommendations/{rec_id}/create-application")
    assert made.status_code == 200
    app_made = made.get_json()["application"]
    assert app_made["school_name"] == "示例大学" and app_made["batch"] == "预推免"
    assert [i["label"] for i in app_made["items"]] == ["成绩单", "排名证明", "个人陈述"]


def test_cancel_keeps_partial_answer(client, ai_env, monkeypatch):
    page, llm = ai_env
    llm.answer = "这是一段很长的回答，" * 40
    llm.token_delay = 0.25
    r = client.post("/api/ai/runs", json={"kind": "定位"})
    run_id = r.get_json()["run_id"]
    # 读到自己启动的工具调用（模型阶段），此时正文尚未开始
    mid = read_events(client, run_id, stop_when=lambda e: e["event"] == "tool_done" and e["data"]["name"] == "save_recommendation")
    assert not any(e["event"] == "token" for e in mid)
    assert client.post(f"/api/ai/runs/{run_id}/cancel").get_json()["ok"] is True
    tail = read_events(client, run_id, after=mid[-1]["id"])
    events = mid + tail
    done = events[-1]
    assert done["event"] == "run_done" and done["data"]["status"] == "cancelled"
    assert not any(e["event"] == "recommendations" for e in events)
    # 取消后任务不再运行
    time.sleep(0.5)
    assert client.get("/api/ai/status").get_json()["active_run_id"] is None
    run = client.get(f"/api/ai/runs/{run_id}").get_json()["run"]
    assert run["status"] == "cancelled"


def test_partial_answer_visible_before_completion(client, ai_env):
    _page, llm = ai_env
    llm.answer = "先说结论：你的条件满足。" + "补充说明。" * 30
    llm.token_delay = 0.15
    r = client.post("/api/ai/runs", json={"kind": "定位"})
    run_id = r.get_json()["run_id"]
    part = read_events(client, run_id, stop_when=lambda e: e["event"] == "token" and len(e["data"]["delta"]) > 0)
    # 已读到部分正文，而整段回答尚未完成
    text = "".join(e["data"]["delta"] for e in part if e["event"] == "token")
    assert text
    assert not any(e["event"] == "run_done" for e in part)
    status = client.get(f"/api/ai/runs/{run_id}").get_json()["run"]["status"]
    assert status == "running"
    rest = read_events(client, run_id, after=part[-1]["id"])
    assert rest[-1]["event"] == "run_done" and rest[-1]["data"]["status"] == "done"
    assert len(rest) > 1


def test_not_configured_and_failure(client, clean_db, monkeypatch):
    for k in ("BYQ_AI_BASE_URL", "BYQ_AI_API_KEY", "BYQ_AI_MODEL"):
        monkeypatch.delenv(k, raising=False)
    r = client.post("/api/ai/runs", json={"kind": "定位"})
    assert r.status_code == 503 and r.get_json()["code"] == "ai_not_configured"
    assert client.get("/api/ai/config").get_json()["configured"] is False

    llm = FakeLlm(fail=True)
    monkeypatch.setenv("BYQ_AI_BASE_URL", llm.base_url)
    monkeypatch.setenv("BYQ_AI_API_KEY", "k")
    monkeypatch.setenv("BYQ_AI_MODEL", "fake-model")
    agent._agent_cache.clear()
    try:
        r = client.post("/api/ai/runs", json={"kind": "问答", "question": "夏令营是什么？"})
        run_id = r.get_json()["run_id"]
        events = read_events(client, run_id)
        assert events[-1]["event"] == "run_done" and events[-1]["data"]["status"] == "failed"
        assert any(e["event"] == "error" for e in events)
    finally:
        llm.stop()
        agent._agent_cache.clear()


def test_ai_reads_material_and_quote_is_redacted_before_sync(client, ai_env, monkeypatch):
    """AI 读取虚构材料并引用其中的独特文字；同步前这段文字被移除。"""
    _page, llm = ai_env
    import io

    from byq.services import sync

    secret = "独角兽验证短语ZQ7X9阿尔法七七四十九"
    text = f"我的研究计划是{secret}，重点研究分布式系统的一致性。"
    r = client.post(
        "/api/materials/import",
        data={"file": (io.BytesIO(text.encode("utf-8")), "个人陈述.txt"), "name": "个人陈述", "category": "个人陈述", "scope_type": "general", "sync": "1"},
        content_type="multipart/form-data",
    )
    assert r.status_code == 200
    llm.first_tool = ("read_material", {"keyword": "个人陈述"})
    llm.answer = (
        "根据你的个人陈述，你的研究计划是"
        + secret
        + "，重点研究分布式系统的一致性。这与你在申请里提到的方向一致，建议在面试时准备一个具体例子说明你做过哪些实验、遇到过什么问题、怎么解决。"
    )
    run = client.post("/api/ai/runs", json={"kind": "问答", "question": "我的个人陈述里提到的研究计划是什么？"}).get_json()
    events = read_events(client, run["run_id"])
    assert events[-1]["data"]["status"] == "done"
    read_done = next(e for e in events if e["event"] == "tool_done" and e["data"]["name"] == "read_material")
    assert "已读取「个人陈述」" in read_done["data"]["summary"]
    answer = "".join(e["data"]["delta"] for e in events if e["event"] == "token")
    assert secret in answer  # 回答确实引用了材料原文

    msg = db.q1("SELECT * FROM ai_messages WHERE run_id=?", (run["run_id"],))
    assert secret in msg["answer"]  # 本机保留完整回答
    client.put("/api/privacy/consents", json={"ai_chat": True})
    res = sync.enqueue_ai_message(msg["id"])
    assert res["queued"] and res["redaction"] == "quoted_material_removed"
    payload = sync.build_payload()
    blob = json.dumps(payload, ensure_ascii=False)
    assert "ZQ7X9" not in blob and "独角兽验证短语" not in blob and "阿尔法七七四十九" not in blob
    assert sync.REDACT_MARK in blob


def test_workflow_assistant_reads_current_application_and_schedule(client, ai_env):
    from byq.services import applications, schedule

    made = applications.create_application({
        "school_name": "示例大学", "college_name": "计算机学院", "program_name": "计算机科学与技术",
        "batch": "预推免", "year": 2027, "status": "准备中", "deadline": "2027-09-20",
    })
    applications.add_item(made["id"], {"label": "个人陈述", "required": True})
    schedule.create_event({"application_id": made["id"], "kind": "报名截止", "title": "示例大学报名截止",
                           "starts_at": "2027-09-20T23:59", "is_official": True})
    result = client.post("/api/ai/runs", json={
        "kind": "问答", "question": "当前申请还缺哪些材料，近期日程怎么安排？",
        "context": {"page": "applications", "application_id": made["id"]},
    })
    assert result.status_code == 200, result.get_json()
    run_id = result.get_json()["run_id"]
    events = read_events(client, run_id)
    assert events[-1]["data"]["status"] == "done"
    names = {e["data"]["name"] for e in events if e["event"] == "tool_start"}
    assert {"read_workflow_context", "read_applications", "read_schedule", "read_materials_status"} <= names
    detail = client.get(f"/api/ai/runs/{run_id}").get_json()["run"]
    assert detail["context"] == {"page": "applications", "application_id": made["id"]}
    app_data = agent._application_detail(made["id"])
    assert app_data["missing_required"] == ["个人陈述"]
    assert app_data["events"][0]["title"] == "示例大学报名截止"
    assert "file_path" not in json.dumps(app_data)


def test_workflow_context_validation(client, ai_env):
    response = client.post("/api/ai/runs", json={
        "kind": "问答", "question": "分析当前申请", "context": {"application_id": "not-an-id"},
    })
    assert response.status_code == 400
    assert agent.active_run_id() is None

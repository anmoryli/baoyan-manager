"""从聊天入口走本机任务，验证结果和授权范围。"""
import asyncio
import io
from types import SimpleNamespace
import json
import threading
import time

import pymupdf
import pytest

from byq import db
from byq.services import assistant_stream, official_lookup, profile_extract, memory


@pytest.fixture
def local(client, clean_db, monkeypatch):
    db.set_setting("ops_user_id","workflow-user")
    monkeypatch.setattr(profile_extract, "profile", lambda: dict(
        major="计算机科学与技术", rank="2",rank_total="120",undergrad_school="西南民族大学",grade="大一"))
    async def forbidden(*args):
        pytest.fail("本机任务不应调用模型")
    monkeypatch.setattr(assistant_stream,"complete",forbidden)
    return client


def start(client, question, files=None, **kwargs):
    data = dict(role="综合规划",direct=True,question=question)
    data.update(kwargs)
    if files:
        response = client.post("/api/assistant/runs",data=dict(data=json.dumps(data),files=files))
    else:
        response = client.post("/api/assistant/runs",json=data)
    assert response.status_code==200, response.json
    return "/api/assistant/runs/"+response.json["id"]


def finish(client,path):
    for _ in range(250):
        row = client.get(path).json
        if row["status"] not in ("running","stopping"):
            assert row["status"]=="done", row
            return row
        time.sleep(.03)
    pytest.fail("本机任务超时")


def test_chat_receipt_when_extraction_fails(monkeypatch):
    from byq.services import assistant_writer

    async def failed(turn):
        raise ValueError("记忆提取失败")

    monkeypatch.setattr(assistant_writer,"check",failed)
    turn = SimpleNamespace(id="test",trace=[],answer="我已经把目标写入长期记忆。请核对院系。")
    asyncio.run(assistant_writer.finish(turn))
    assert turn.answer == "本轮没有确认写入长期记忆。请核对院系。"


def test_memory_receipt_and_identity(local):
    row = finish(local,start(local,"把我想去华东师大写进长期记忆"))
    assert "华东师范大学" in row["answer"] and "计划" not in row["answer"]
    assert memory.search("workflow-user",enabled_only=True)[0]["content"]=="华东师范大学"
    again = finish(local,start(local,"？",thread=row["thread"]))
    assert "华东师范大学" in again["answer"]
    assert "保研助手" in finish(local,start(local,"你是谁",role="实践与履历"))["answer"]
    assert "专业共 120 人" in finish(local,start(local,"我的排名多少"))["answer"]


def test_school_exclusions(local,monkeypatch):
    db.set_setting("ops_user_id","exclusion-user")
    def forbidden(*args,**kwargs):
        pytest.fail("排除的学校不应继续查官网")
    monkeypatch.setattr(official_lookup,"search",forbidden)
    answer = finish(local,start(local,"记住，以后不要推荐川大和武大"))["answer"]
    assert answer.count("已从后续定位中排除")==2
    assert "按你的择校偏好排除" in finish(local,start(local,"四川大学能申请吗"))["answer"]
    assert "没有写入" in finish(local,start(local,"记住，不推荐川大但推荐其他学校"))["answer"]


def test_supplement_college_and_year(local,monkeypatch):
    monkeypatch.setattr(official_lookup,"search",lambda *a,**kw:[])
    assert "没有课程记录" in finish(local,start(local,"我的绩点是多少"))["answer"]
    from byq.services import assistant_workflow
    first = assistant_workflow.route("帮我准备华东师大夏令营材料","综合规划")
    second = assistant_workflow.route("2099年计算机学院","综合规划",first)
    assert second == dict(kind="bundle",schools=["华东师范大学"],college="计算机学院",
                          year="2099",stage="夏令营",export=True)
    assert not assistant_workflow.route("只看计算机学院","综合规划",second)["export"]


def notice(school, **more):
    item = dict(school=school,college="计算机学院",title=school+"计算机学院接收推免生公告",year=2099,
                url="https://cs.ecnu.edu.cn/example",verified=True,stage="预推免",apply_end="2099-09-30",
                conditions=["专业排名前10%"],text="专业排名前10%。",materials=["成绩单","个人简历"])
    return dict(item,**more)


def pdf(name, value):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30,45),value)
        return io.BytesIO(doc.tobytes()),name+".pdf"


def test_real_order_and_access(local,monkeypatch):
    def search(school,**kw):
        assert school=="华东师范大学"
        return [notice(school)]
    monkeypatch.setattr(official_lookup,"search",search)
    path=start(local,"帮我整理华东师大计算机学院申请材料", [pdf("简历","cv"),pdf("成绩单","grades")])
    row=finish(local,path)
    assert row["workflow"]["pdf"] and not row["workflow"]["draft"]
    assert "sha256" not in str(row) and "byq-authorized" not in str(row)
    res=local.get(path+"/pdf?download=1")
    assert res.status_code==200 and "attachment" in res.headers["Content-Disposition"]
    with pymupdf.open(stream=res.data,filetype="pdf") as doc:
        assert [p.get_text().strip() for p in doc]==["grades","cv"]
    res.close()
    history=local.get("/api/assistant",query_string={"thread":row["thread"]}).json
    assert history["items"][0]["workflow"]["pages"]==2
    db.set_setting("ops_user_id","other")
    assert local.get(path+"/pdf").status_code==404


def test_no_evidence_draft_and_no_forged_paths(local,monkeypatch):
    monkeypatch.setattr(official_lookup,"search",lambda *a,**kw:[])
    path=start(local,"整理华东师大材料",[pdf("成绩单","grades")],paths=["arbitrary"])
    workflow=finish(local,path)["workflow"]
    assert workflow["draft"] and workflow["missing"] and workflow["pages"]==2
    assert local.post("/api/assistant/runs",data=dict(data="{}",files=pdf("../成绩单","x"))).status_code==400


def test_policy_and_recommendations(local,monkeypatch):
    def search(school,**kw):
        if kw["purpose"]=="policy":
            assert kw["college"]=="计算机学院" and school=="西南民族大学"
            return [notice(school,text="必修课程成绩全部合格。")]
        return [notice(school, text="申请人须来自双一流建设高校。")]
    monkeypatch.setattr(official_lookup,"search",search)
    row=finish(local,start(local,"我刚上大一，按本校学院推免政策该准备什么？"))
    assert "必修课程成绩全部合格" in row["answer"]
    row=finish(local,start(local,"武汉大学计算机学院能申请吗？"))
    assert "排除" in row["answer"] and "双一流" in row["answer"]
    assert "全国排名" not in row["answer"]
    assert "没有核验通过" in finish(local,start(local,"根据我的档案做一次院校定位"))["answer"]


def test_stop_before_file_use(local,monkeypatch):
    waiting = threading.Event()
    def search(*args,**kw):
        waiting.set()
        kw["cancel"].wait(3)
        return []
    monkeypatch.setattr(official_lookup,"search",search)
    path=start(local,"整理华东师大材料",[pdf("简历","cv")])
    assert waiting.wait(2)
    local.post(path,json=dict(stop=True))
    for _ in range(120):
        if local.get(path).json["status"]=="cancelled":
            break
        time.sleep(.02)
    assert local.get(path).json["status"]=="cancelled"
    assert local.get(path+"/pdf").status_code==404

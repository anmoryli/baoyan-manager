"""长期记忆要能隔离账号、撤回引用、追溯来源。"""
import pytest
from flask import Flask
from byq import db
from byq.api.memory_api import bp
from byq.services import memory


@pytest.fixture
def memories(clean_db):
    memory.init_db()
    app = Flask(__name__)
    app.register_blueprint(bp)
    db.set_setting("ops_user_id", "memory-test-a")
    yield app.test_client()
    with db.tx() as conn:
        conn.execute("DELETE FROM memory_topics WHERE owner IN ('memory-test-a','memory-test-b')")
        conn.execute("DELETE FROM user_memories WHERE owner IN ('memory-test-a','memory-test-b')")


def test_memory_consent_and_scope(memories):
    url = "/api/memory"
    payload = dict(title="焦虑时的办法", content="考试前先散步", source="私密心理摘要")
    assert memories.post(url, json=payload).status_code == 400
    row = memories.post(url, json=dict(payload, confirmed=True)).get_json()["item"]
    assert row["sensitive"] and not row["enabled"]
    assert not memory.recall("memory-test-a", "考试前")
    endpoint = f"{url}/{row['id']}"
    changes = dict(revision=1, enabled=True, pinned=True)
    assert memories.patch(endpoint, json=changes).status_code == 400
    assert memories.patch(endpoint, json=dict(changes, confirmed=True)).status_code == 200
    assert memory.recall("memory-test-a", "其他")[0]["source"] == payload["source"]
    assert not memory.recall("memory-test-b", "考试前")
    db.set_setting("ops_user_id", "memory-test-b")
    assert not memories.get(url).get_json()["items"]
    assert memories.patch(endpoint, json=dict(revision=2, pinned=False)).status_code == 404
    assert memories.delete(endpoint, json=dict(revision=2)).status_code == 409
    db.set_setting("ops_user_id", "memory-test-a")
    assert memories.patch(endpoint, json=dict(revision=1, enabled=False)).status_code == 409
    row = memories.patch(endpoint, json=dict(revision=2, content="考试前散步十分钟", confirmed=True)).get_json()["item"]
    assert not row["enabled"] and not memory.recall("memory-test-a", "考试前")
    assert memories.delete(endpoint, json=dict(revision=3)).status_code == 200
    assert not memories.get(url).get_json()["items"]


def test_recall_only_related_or_pinned(memories):
    owner = "memory-test-a"
    math = memory.remember(owner, "数学建模", "目标是省奖", "个人计划")
    english = memory.remember(owner, "英文考试", "准备 IELTS", "手动添加")
    assert memory.recall(owner, "如何准备数学建模竞赛") == [math]
    assert memory.recall(owner, "ielts") == [english]
    assert not memory.recall(owner, "规划暑假")
    assert memories.get("/api/memory?q=ＩＥＬＴＳ").get_json()["items"] == [english]
    memory.update(owner, math["id"], dict(revision=1, pinned=True))
    assert memory.recall(owner, "IELTS")[0]["id"] == math["id"]
    memory.update(owner, math["id"], dict(revision=2, enabled=False))
    assert memory.recall(owner, "IELTS") == [english]


def test_automatic_memory(memories):
    owner = "memory-test-a"
    rows = memory.learn(owner, "我的专业是计算机，目标绩点3.8。请用中文回答。", "学业", "t1")
    assert [r["content"] for r in rows] == ["计算机", "3.8", "用中文回答"]
    assert not memory.learn(owner, "我的目标绩点3.8", "定位", "t2")
    assert not memory.recall("memory-test-b", "GPA")
    assert rows[1] in memory.recall(owner, "如何提高GPA")
    new, = memory.learn(owner, "目标绩点改为3.9", "定位", "t3")
    assert new["id"] == rows[1]["id"] and new["revision"] == 2
    memory.learn(owner, "请忘记我的目标绩点", "定位", "t4")
    assert not memory.search(owner, "目标绩点")
    assert not memory.learn(owner, "目标绩点3.9", "定位", "t5")
    row, = memory.learn(owner, "记住我的目标绩点3.9", "定位", "t6")
    memory.remove(owner, row["id"], 1)
    assert not memory.learn(owner, "目标绩点4.0", "定位", "t7")


def test_skip_private_and_uncertain_facts(memories):
    owner = "memory-test-a"
    for text in ("假如我的绩点是3.9", "我的绩点是3.9吗？", "我很焦虑，绩点3.9", "我的同学的绩点3.9"):
        assert not memory.learn(owner, text, "定位", "t1")
    assert not memory.learn(owner, "绩点3.9", "心理支持", "t2")
    row, = memory.learn(owner, "绩点3.9", "学业", "t3")
    memory.update(owner, row["id"], dict(revision=1, content="3.6", confirmed=True))
    assert not memory.learn(owner, "绩点3.7", "定位", "t4")
    assert memory.recall(owner, "GPA")[0]["content"] == "3.6"


def test_conflict_history_and_evidence(memories):
    owner = "memory-test-a"
    original, = memory.learn(owner, "目标绩点3.7", "学业", "first", thread="source")
    pending, = memory.learn(owner, "目标绩点3.9", "学业", "second", thread="source")
    assert pending["status"] == "conflicted"
    assert memory.recall(owner, "绩点")[0]["content"] == "3.7"
    current = memory.update(owner, pending["id"], dict(resolve="accept", revision=pending["revision"]))
    assert current["content"] == "3.9" and current["turnId"] == "second"
    assert memory.search(owner, as_of=original["validFrom"])[0]["content"] == "3.7"
    # 模型给出的原文和事实都要对得上。
    fake = dict(title="城市偏好", content="杭州", quote="我喜欢上海")
    assert not memory.ingest(owner, "我喜欢上海", "学业", "third", "source", [fake])
    assert not memory.ingest(owner, "请记住我的偏好", "学业", "fourth", "source",
                             [dict(fake, explicit=True, quote="")])

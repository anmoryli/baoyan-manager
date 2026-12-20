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

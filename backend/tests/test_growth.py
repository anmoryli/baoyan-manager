"""使用独立测试库验证跨账号、旧版本和导入中断。"""
from byq import db


def test_growth_transaction_and_owner(client, clean_db):
    def save(*items):
        return client.post("/api/growth", json={"items": items})

    row = {"kind": "course", "title": "数学", "data": {"credits": 3}}
    db.set_setting("ops_user_id", "growth-a")
    one = save(row).get_json()["items"][0]
    assert save(dict(one, title="线代"), dict(row, title="")).status_code == 400
    assert client.get("/api/growth?kind=course").get_json()["items"] == [one]
    two = save(dict(one, title="线代")).get_json()["items"][0]
    assert two["revision"] == 2
    assert save(one).status_code == 409
    db.set_setting("ops_user_id", "growth-b")
    assert client.get("/api/growth").get_json()["items"] == []
    assert save(two).status_code == 409
    url = f'/api/growth/{two["id"]}'
    assert client.delete(url, json=two).status_code == 409
    db.set_setting("ops_user_id", "growth-a")
    assert client.delete(url, json=two).status_code == 200


def test_consent_and_model_change(client, clean_db, monkeypatch):
    from byq.services import llm
    from types import SimpleNamespace

    cfg = dict(base_url="http://example.org", api_key="test", model="test")
    monkeypatch.setattr(llm, "_local_config", lambda: cfg)
    url = "/api/growth/advisor"
    assert client.get(url).status_code == 400
    cfg["base_url"] = "https://example.org"
    preview = client.get(url).get_json()
    assert "api_key" not in preview
    data = dict(preview, text="仅个人选中的资料")
    assert client.post(url, json=data).status_code == 403
    data["consent"] = True
    assert client.post(url, json=dict(data, model="old")).status_code == 409
    sent = []

    def answer(messages):
        sent.append(messages[-1])
        return SimpleNamespace(content="任务|联系导师|")

    monkeypatch.setattr(llm, "chat_model", lambda snapshot: SimpleNamespace(invoke=answer))
    assert client.post(url, json=data).get_json()["answer"] == "任务|联系导师|"
    assert sent == [("human", data["text"])]


def test_undo_preserves_followup_changes(client, clean_db):
    from byq.services.growth import save_batch, list_records

    with client.application.app_context():
        advice, = save_batch([dict(kind="advice", title="计划", data={"accepted": [0, 1]})])
        goals = save_batch([dict(kind="goal", title="任务", data=dict(advice=advice["id"], step=i)) for i in range(2)])
        save_batch([dict(goals[1], title="已经修改")])
        url = "/api/growth/undo"
        assert client.post(url, json=dict(report=advice, step=1, goalId=goals[1]["id"])).status_code == 409
        assert client.post(url, json=dict(report=advice, step=0, goalId=goals[0]["id"])).status_code == 200
        assert list_records("advice")[0]["data"]["accepted"] == [1]
        assert [r["title"] for r in list_records("goal")] == ["已经修改"]


def test_restore_growth_and_original(client, clean_db, tmp_path):
    from byq import config
    from byq.services import backup

    row = {"kind": "policy", "title": "数学系推免细则", "data": {"clause": "示例条款", "year": "2027"}}
    original = config.MATERIALS_DIR / "政策.txt"
    original.write_text("示例条款", encoding="utf8")
    saved = client.post("/api/growth", json={"items": [row]}).get_json()["items"]
    archive = tmp_path / "成长记录.zip"
    backup.create_backup(archive)
    client.post("/api/growth", json={"items": [dict(saved[0], title="新版")]})
    original.write_text("修订", encoding="utf8")
    result = backup.restore(archive)
    assert result["pre_restore_backup"]
    assert client.get("/api/growth").get_json()["items"] == saved
    assert original.read_text(encoding="utf8") == "示例条款"


def test_advice_reused_across_windows(client, clean_db):
    # 同一个回答只能创建一份计划，其他账号的记录互相独立。
    from byq import db
    body = {"items": [{"kind": "advice", "title": "周计划", "data": {"turnId": "turn-1"}}]}
    db.set_setting("ops_user_id", "student-a")
    assert client.post("/api/growth", json=body).status_code == 200
    assert client.post("/api/growth", json=body).status_code == 400
    db.set_setting("ops_user_id", "student-b")
    assert client.post("/api/growth", json=body).status_code == 200

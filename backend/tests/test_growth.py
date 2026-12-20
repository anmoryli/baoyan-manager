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


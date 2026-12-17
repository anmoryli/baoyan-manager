"""验证专栏重试、官网接管、同地址正文更新和高校计数。"""
from byq import db
from byq.services import desktop_notices as desktop, notices, scraper


def test_topic_and_school_count(client, clean_db, monkeypatch):
    db.set_setting("desktop_topic", {})
    item = dict(url="https://example.edu.cn/2027", school="北京大学", title="优秀大学生报名公告", date="2026-09-01")
    other = dict(item, school="示例研究所", url="https://example.edu.cn/org")
    monkeypatch.setattr(desktop.recommended, "collect", lambda: iter([item, other]))
    assert desktop._topic()
    assert not desktop._topic()
    # 跨过下一轮时间，服务器首页出现新通知，旧链接保持单份。
    from types import SimpleNamespace
    deadline = db.get_setting("desktop_topic")["next"]
    monkeypatch.setattr(desktop, "time", SimpleNamespace(time=lambda: deadline + 1))
    latest = dict(item, url="https://example.edu.cn/new", title="最新推免预报名")
    monkeypatch.setattr(desktop.recommended, "collect", lambda: iter([latest, item]))
    assert desktop._topic()
    progress = client.get("/api/notices/meta").get_json()["national"]
    assert progress["topic_updated"] and progress["schools"] == 1 and progress["total"] == 3

    # 同一个链接先由专栏发现，官网补全正文后，下一次专栏刷新不会覆盖它。
    source = notices.get_source("pku_cs")
    text = "接收推免生，报名截止到9月20日"
    notices.upsert_notice(source, item, dict(text=text))
    desktop._save(desktop.TOPIC, [item])
    row = db.q1("SELECT source_id,raw_text FROM notices WHERE url=?", (item["url"],))
    assert row == dict(source_id="pku_cs", raw_text=text)


def test_topic_failure_does_not_block_directory(clean_db, monkeypatch):
    db.set_setting("desktop_topic", {})
    def broken():
        raise ValueError("网页异常")
    monkeypatch.setattr(desktop.recommended, "collect", broken)
    calls = []
    monkeypatch.setattr(desktop.desktop_catalog, "step", lambda: calls.append(1) or iter([]))
    desktop._step()
    desktop._step()
    assert calls == [1] and desktop.progress()["topic_error"]


def test_same_url_recheck(clean_db, monkeypatch):
    source = dict(notices.get_source("pku_cs"), desktop=True)
    item = dict(url="https://cs.pku.edu.cn/stable", title="接收推免生公告", date=notices.today())
    notices.upsert_notice(source, item, {"text": "申请截止时间为9月20日"})
    db.execute("UPDATE notices SET fetched_at='2020-01-01T00:00:00+08:00' WHERE url=?", (item["url"],))
    monkeypatch.setattr(scraper, "fetch_list", lambda s: dict(items=[item]))
    monkeypatch.setattr(scraper, "fetch_detail", lambda *a: dict(text="申请截止时间为9月25日"))
    assert notices.refresh_source(source)["updated"] == 1
    assert notices.refresh_source(source)["updated"] == 0
    assert "9月25日" in db.q1("SELECT raw_text FROM notices WHERE url=?", (item["url"],))["raw_text"]


def test_aggregator_confirmed_by_topic(clean_db):
    item = dict(url="https://example.edu.cn/original", school="北京大学", title="优秀大学生推免公告")
    notices.upsert_notice(dict(id="agg", kind="aggregator"), item, {"text": "完整的推免报名说明"})
    for _ in range(2):
        desktop._save(desktop.TOPIC, [item])
    row = db.q1("SELECT is_aggregator,raw_text FROM notices WHERE url=?", (item["url"],))
    assert row == dict(is_aggregator=0, raw_text="完整的推免报名说明")

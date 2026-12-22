"""通知解析、条件比对、档案提取、同步脱敏与邮件提醒。"""
from __future__ import annotations

import io
import json
import time
from datetime import datetime, timedelta

import pytest

from byq import db
from byq.services import conditions, notices, profile_extract, reminders, schedule, sync
from tests.fakes import FakeSmtp, make_memory_keyring


# ---------------------------------------------------------------- 通知解析


def test_apply_window_variants():
    start, end, note = notices.extract_apply_window("报名时间：2026年6月1日—6月20日。请在截止时间前提交。", "2026-05-20")
    assert (start, end, note) == ("2026-06-01", "2026-06-20", "官网未注明")
    start, end, note = notices.extract_apply_window("申请截止时间：2026年6月20日17:00", "2026-06-01")
    assert (start, end, note) == ("2026-06-20", None, "") or (end, note) == ("2026-06-20", "")
    start, end, note = notices.extract_apply_window("即日起至2026年9月10日24:00接受报名。", "2026-08-20")
    assert end == "2026-09-10" and note == ""
    start, end, note = notices.extract_apply_window("请于6月15日前提交材料。", "2026-05-01")
    assert end == "2026-06-15" and note == "官网未注明"
    start, end, note = notices.extract_apply_window("本通知不含任何日期。", "2026-05-01")
    assert (start, end, note) == (None, None, "")


def test_conditions_and_materials_extraction():
    text = (
        "申请条件：1. 拥护中国共产党的领导。2. 专业排名前20%。3. 英语六级425分以上。4. 应届本科毕业生。\n"
        "申请材料：\n1. 成绩单\n2. 排名证明\n3. 个人陈述\n4. 两封专家推荐信\n联系方式：0571-12345678"
    )
    conds = notices.extract_conditions(text)
    assert "专业排名前20%" in conds
    assert "英语六级425分以上" in conds
    assert "应届本科毕业生" in conds
    assert not any(c.startswith("申请条件") for c in conds)
    mats = notices.extract_materials(text)
    assert mats == ["成绩单", "排名证明", "个人陈述", "两封专家推荐信"]
    assert notices.material_category("两封专家推荐信") == "推荐信"


def test_parse_notice_and_supersede(clean_db):
    src = {"id": "zju", "school": "浙江大学", "college": "计算机科学与技术学院", "region": "浙江", "disciplines": ["计算机科学与技术"], "kind": "college", "config": {}}
    text = "浙江大学计算机科学与技术学院2027年接收推免生通知。报名时间：2026年9月1日至9月15日。申请条件：专业排名前20%。申请材料：成绩单、个人陈述。"
    p = notices.parse_notice("浙江大学计算机科学与技术学院2027年接收推免生通知", text, [{"url": "https://example.edu.cn/apply", "text": "报名系统"}], src, "2026-08-20", "https://example.edu.cn/n1")
    assert p["school"] == "浙江大学" and p["college"] == "计算机科学与技术学院"
    assert p["year"] == 2027 and p["category"] == "预推免" and p["stage"] == "预推免"
    assert p["apply_start"] == "2026-09-01" and p["apply_end"] == "2026-09-15" and p["deadline_time_note"] == "官网未注明"
    assert p["entry_url"] == "https://example.edu.cn/apply"
    assert p["program"] == "计算机科学与技术"

    old_id, action = notices.upsert_notice(src, {"url": "https://example.edu.cn/n1", "title": p["title"], "date": "2026-08-20"}, {"text": text, "links": []})
    assert action == "new"
    # 重复公告：同标题同日期
    dup_id, action = notices.upsert_notice(src, {"url": "https://example.edu.cn/n1-copy", "title": p["title"], "date": "2026-08-20"}, {"text": text, "links": []})
    assert action == "duplicate" and db.q1("SELECT duplicate_of FROM notices WHERE id=?", (dup_id,))["duplicate_of"] == old_id
    # 延期公告
    late = "关于浙江大学计算机科学与技术学院2027年接收推免生通知延期的公告。报名截止时间调整为2026年9月20日。"
    late_id, action = notices.upsert_notice(src, {"url": "https://example.edu.cn/n2", "title": "关于浙江大学计算机科学与技术学院2027年接收推免生通知延期的公告", "date": "2026-09-10"}, {"text": late, "links": []})
    row = db.q1("SELECT supersedes_id, change_flag FROM notices WHERE id=?", (late_id,))
    assert row["supersedes_id"] == old_id and row["change_flag"] == "延期"
    assert notices.apply_status(notices.notice_dict(db.q1("SELECT * FROM notices WHERE id=?", (old_id,)))) in ("报名中", "未开始", "已截止", "未注明")
    # 搜索不会返回重复公告
    res = notices.search({"school": "浙江大学"})
    assert all(n["id"] != dup_id for n in res["items"])


def test_impact_and_apply_change(client, clean_db):
    sid = db.execute("INSERT INTO schools(name, created_at) VALUES('甲大学', ?)", (db.now_iso(),))
    cid = db.execute("INSERT INTO colleges(school_id, name) VALUES(?, '计算机学院')", (sid,))
    pid = db.execute("INSERT INTO programs(college_id, name) VALUES(?, '计算机科学与技术')", (cid,))
    nid = db.execute(
        """INSERT INTO notices(url, title, school, college, program, year, category, stage, apply_end, deadline_time_note, conditions, materials, fetched_at)
           VALUES('https://e.edu.cn/1', '甲大学计算机学院2027年接收推免生通知', '甲大学', '计算机学院', '计算机科学与技术', 2027, '预推免', '预推免', '2026-09-15', '官网未注明', '[]', '[]', ?)""",
        (db.now_iso(),),
    )
    r = client.post(f"/api/notices/{nid}/create-application", json={"batch": "预推免"}).get_json()
    app = r["application"]
    assert app["deadline"] == "2026-09-15"
    assert any(e["kind"] == "报名截止" and e["starts_at"].startswith("2026-09-15") for e in app["events"])
    # 官方改期
    db.execute("UPDATE notices SET apply_end='2026-09-20', change_flag='改期' WHERE id=?", (nid,))
    db.execute(
        "INSERT INTO notice_revisions(notice_id, fetched_at, content_hash, title, diff, changes) VALUES(?,?,?,?,?,?)",
        (nid, db.now_iso(), "h", "t", "官方原文内容发生变化", db.jdumps({"apply_end": ["2026-09-15", "2026-09-20"]})),
    )
    ch = client.get("/api/notices/changes").get_json()["items"]
    assert ch and ch[0]["applications"][0]["deadline_changed"] is True
    assert ch[0]["applications"][0]["new_deadline"] == "2026-09-20"
    res = client.post(f"/api/notices/{nid}/apply-change").get_json()
    assert res["ok"] and res["applications"] == 1 and res["events"] >= 1
    app2 = client.get(f"/api/applications/{app['id']}").get_json()["application"]
    assert app2["deadline"] == "2026-09-20"
    assert any(e["starts_at"].startswith("2026-09-20") for e in app2["events"] if e["kind"] == "报名截止")


# ---------------------------------------------------------------- 条件比对


def test_condition_rules_and_compare():
    rules = conditions.parse_rules("申请者须专业排名前20%，英语六级425分以上，雅思6.5，GPA 3.0")
    kinds = {r["type"] for r in rules}
    assert {"rank_percent", "cet6", "ielts", "gpa"} <= kinds
    assert conditions.parse_rules("排名在前5名")[0]["type"] == "rank"
    profile = {"rank": "5", "rank_total": "120", "cet6": "560", "major": "计算机科学与技术", "qualification": "已确定具备"}
    notice = {"conditions": ["专业排名前20%", "英语六级425分以上", "雅思6.5", "应届本科毕业生", "专业背景：计算机科学与技术"], "url": "u", "title": "t"}
    cmp = conditions.compare(profile, notice, verified=True)
    by = {c["type"]: c for c in cmp["hard_conditions"]}
    assert by["rank_percent"]["met"] is True and by["rank_percent"]["your_value"] == "4.2%"
    assert by["cet6"]["met"] is True
    assert by["ielts"]["met"] is None  # 档案没填雅思 → 缺少证据
    assert by["degree"]["met"] is True and by["major"]["met"] is True
    assert cmp["status"] == "待核实"
    assert any("雅思" in m for m in cmp["missing_evidence"])
    assert all(c["kind"] == "官网明文" for c in cmp["hard_conditions"])
    cmp2 = conditions.compare(profile, {"conditions": ["专业排名前20%", "英语六级425分以上"], "url": "u", "title": "t"}, verified=True)
    assert cmp2["status"] == "符合硬性条件"
    cmp3 = conditions.compare(profile, {"conditions": ["专业排名前1%"], "url": "u", "title": "t"}, verified=True)
    assert cmp3["status"] == "不满足硬性条件"
    assert conditions.band_for_grade(profile) == "前5%" and conditions.band_for_english(profile) == "六级"


# ---------------------------------------------------------------- 档案提取


def test_profile_extraction_with_provenance(client, clean_db):
    text = (
        "姓名：林知夏\n本科院校：示例大学\n专业：计算机科学与技术\n成绩排名：5/120\nGPA：3.8\n"
        "英语四级：610\n英语六级：560\n科研经历：参与省级大创项目\n竞赛获奖：ACM区域赛银奖\n"
        "兴趣方向：人工智能\n意向地区：上海、浙江\n"
    )
    r = client.post("/api/materials/import", data={"file": (io.BytesIO(text.encode("utf-8")), "简历.txt"), "name": "简历", "category": "简历", "scope_type": "general", "sync": "1"}, content_type="multipart/form-data")
    assert r.status_code == 200
    mid = r.get_json()["materials"][0]["id"]
    ex = client.post("/api/profile/extract", json={"material_ids": [mid]}).get_json()["items"]
    keys = {i["key"]: i for i in ex}
    for k in ("name", "undergrad_school", "major", "rank", "rank_total", "gpa", "cet4", "cet6", "research", "competitions", "interests", "region_pref"):
        assert k in keys, k
    assert keys["rank"]["value"] == "5" and keys["rank_total"]["value"] == "120"
    assert keys["region_pref"]["value"] == "上海、浙江"
    assert all(i["excerpt"] for i in ex)
    applied = client.post("/api/profile/apply-extract", json={"items": ex}).get_json()
    assert applied["applied"] == len(ex)
    fields = {f["key"]: f for f in client.get("/api/profile").get_json()["fields"]}
    assert fields["major"]["value"] == "计算机科学与技术"
    assert fields["major"]["source"] == "extracted" and "专业" in fields["major"]["source_excerpt"]
    # 手动纠错
    client.put("/api/profile/fields/major", json={"value": "软件工程"})
    fields = {f["key"]: f for f in client.get("/api/profile").get_json()["fields"]}
    assert fields["major"]["value"] == "软件工程" and fields["major"]["source"] == "manual"


# ---------------------------------------------------------------- 同步脱敏


def test_sync_redaction_and_whitelist(client, clean_db):
    secret = "独角兽验证短语ZQ7X9阿尔法七七四十九"
    text = f"我的研究计划是{secret}，重点研究分布式系统的一致性。"
    r = client.post("/api/materials/import", data={"file": (io.BytesIO(text.encode("utf-8")), "个人陈述.txt"), "name": "个人陈述", "category": "个人陈述", "scope_type": "general", "sync": "1"}, content_type="multipart/form-data")
    assert r.status_code == 200
    db.execute("INSERT INTO profile_fields(key, value, source, updated_at) VALUES('major', '计算机科学与技术', 'manual', ?)", (db.now_iso(),))
    db.execute("INSERT INTO profile_fields(key, value, source, updated_at) VALUES('rank', '5', 'manual', ?)", (db.now_iso(),))
    db.execute("INSERT INTO profile_fields(key, value, source, updated_at) VALUES('rank_total', '120', 'manual', ?)", (db.now_iso(),))

    # 未授权：不入队
    answer = (
        "根据你的个人陈述，你的研究计划是"
        + secret
        + "，重点研究分布式系统的一致性。这与你在申请里提到的方向一致，建议在面试时准备一个具体例子说明你做过哪些实验、遇到过什么问题、怎么解决。"
    )
    mid = db.execute("INSERT INTO ai_messages(run_id, question, answer, share_status, created_at) VALUES('r1', '我的研究计划是什么？', ?, 'pending', ?)", (answer, db.now_iso()))
    res = sync.enqueue_ai_message(mid)
    assert res["queued"] is False and res["reason"] == "no_consent"

    # 授权 AI 对话后：引用材料原文的回答先移除再入队
    client.put("/api/privacy/consents", json={"ai_chat": True, "profile": True})
    res = sync.enqueue_ai_message(mid)
    assert res["queued"] and res["redaction"] == "quoted_material_removed"
    ov = client.get("/api/privacy/overview").get_json()
    blob = json.dumps(ov["pending"], ensure_ascii=False)
    assert "ZQ7X9" not in blob and "独角兽验证短语" not in blob and "阿尔法七七四十九" not in blob
    assert sync.REDACT_MARK in blob
    msg = [m for m in ov["ai_messages"] if m["id"] == mid][0]
    assert msg["share_status"] == "queued" and "已移除" in msg["share_note"]

    # 无法可靠移除：整条留在本机
    mid2 = db.execute("INSERT INTO ai_messages(run_id, question, answer, share_status, created_at) VALUES('r2', '复述我的材料', ?, 'pending', ?)", (text, db.now_iso()))
    res2 = sync.enqueue_ai_message(mid2)
    assert res2["queued"] is False and res2["reason"] == "local_only"
    assert db.q1("SELECT share_status FROM ai_messages WHERE id=?", (mid2,))["share_status"] == "local_only"

    # 普通问答：原样入队
    mid3 = db.execute("INSERT INTO ai_messages(run_id, question, answer, share_status, created_at) VALUES('r3', '夏令营和预推免有什么区别？', '夏令营一般在暑期举行，预推免多在八九月。', 'pending', ?)", (db.now_iso(),))
    res3 = sync.enqueue_ai_message(mid3)
    assert res3["queued"] and res3["redaction"] == "none"
    payload = sync.build_payload()
    assert set(payload) == {"client_id", "app_version", "sent_at", "consents", "profile", "applications", "ai_messages", "sync_state"}
    assert set(payload["profile"]) == {"major", "grade_band", "english_band", "region_pref"}
    assert payload["profile"]["grade_band"] == "前5%"
    raw = json.dumps(payload, ensure_ascii=False)
    assert "ZQ7X9" not in raw and "独角兽" not in raw and "林知夏" not in raw
    assert any(m["answer"].startswith("夏令营一般") for m in payload["ai_messages"])

    # 关闭授权：待发记录被清除，消息标记为未授权
    client.put("/api/privacy/consents", json={"ai_chat": False})
    ov = client.get("/api/privacy/overview").get_json()
    assert ov["pending"]["ai_messages"] == []
    assert all(m["share_status"] != "queued" for m in ov["ai_messages"])


# ---------------------------------------------------------------- 邮件提醒


@pytest.fixture()
def mail(monkeypatch):
    import keyring

    mem = make_memory_keyring()
    keyring.set_keyring(mem)
    smtp = FakeSmtp()
    r = reminders.update_mail_settings({"host": "127.0.0.1", "port": smtp.port, "security": "none", "username": "u@example.com", "password": "auth-code", "from_name": "保研提醒", "recipient": "me@example.com", "enabled": True})
    assert r["has_password"] and reminders.mail_configured()
    # 密码在系统凭据存储里，不在数据库里
    row = db.q1("SELECT * FROM mail_settings WHERE id=1")
    assert "auth-code" not in json.dumps(row, ensure_ascii=False)
    yield smtp, mem
    smtp.stop()


def test_reminder_send_dedupe_and_missed(client, clean_db, mail):
    smtp, _mem = mail
    now = datetime.now()
    ev = schedule.create_event({"kind": "报名截止", "title": "甲大学计算机学院报名截止", "starts_at": (now + timedelta(minutes=30)).isoformat(timespec="minutes"), "remind_offsets": [60]})
    stats = reminders.scan()
    assert stats["sent"] == 1 and len(smtp.messages) == 1
    assert "甲大学计算机学院报名截止" in smtp.messages[0]["subject"]
    assert smtp.messages[0]["to"] == "me@example.com"
    # 去重：再扫描不会重复发送
    assert reminders.scan()["sent"] == 0 and len(smtp.messages) == 1
    log = reminders.logs()[0]
    assert log["status"] == "sent" and log["dedupe_key"].startswith(f"{ev['id']}:60:")

    # 程序关闭期间错过：计划时间早于上次检查
    schedule.create_event({"kind": "面试", "title": "乙大学面试", "starts_at": (now + timedelta(minutes=20)).isoformat(timespec="minutes"), "remind_offsets": [60]})
    db.set_setting("reminder_last_check", now.isoformat(timespec="seconds"))
    stats = reminders.scan()
    assert stats["missed"] == 1 and len(smtp.messages) == 1
    missed = reminders.missed()
    assert len(missed) == 1 and missed[0]["event_title"] == "乙大学面试"
    res = reminders.send_missed()
    assert res["sent"] == 1 and len(smtp.messages) == 2
    assert reminders.missed() == []

    # 改期：旧的待发提醒作废，新时间重新计算
    ev2 = schedule.create_event({"kind": "提交材料", "title": "丙大学提交材料", "starts_at": (now + timedelta(minutes=25)).isoformat(timespec="minutes"), "remind_offsets": [60]})
    schedule.update_event(ev2["id"], {"starts_at": (now + timedelta(days=2)).isoformat(timespec="minutes")})
    db.set_setting("reminder_last_check", now.isoformat(timespec="seconds"))
    assert reminders.scan()["sent"] == 0
    assert len(smtp.messages) == 2


def test_reminder_failure_retry(client, clean_db, mail):
    smtp, _mem = mail
    now = datetime.now()
    schedule.create_event({"kind": "报名截止", "title": "丁大学报名截止", "starts_at": (now + timedelta(minutes=30)).isoformat(timespec="minutes"), "remind_offsets": [60]})
    smtp.fail = True
    stats = reminders.scan()
    assert stats["failed"] == 1
    log = reminders.logs()[0]
    assert log["status"] == "failed" and log["attempts"] == 1 and log["next_attempt_at"]
    # 换一台可用的 SMTP 后重试
    smtp2 = FakeSmtp()
    reminders.update_mail_settings({"port": smtp2.port})
    res = reminders.retry(log["id"])
    assert res["ok"] and len(smtp2.messages) == 1
    assert reminders.logs()[0]["status"] == "sent"
    # 测试发送
    t = reminders.send_test()
    assert t["ok"], t
    assert len(smtp2.messages) == 2
    smtp2.stop()
    _ = time

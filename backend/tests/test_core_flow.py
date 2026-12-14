"""核心验收：两所学校、同校两个学院、同院两个方向，共用成绩单；专用陈述隔离；排序独立；
1 页封面 + 1 页目录 + 2 页成绩单 + 1 页陈述的实时预览与导出页码。"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pymupdf


def _norm(text: str) -> str:
    """测试用 PDF 由 Noto 字体生成，提取时空格为 NBSP、连字符为 U+2011。"""
    return text.replace("\u2011", "-").replace("\xa0", " ")


def _page_text(doc, index: int) -> str:
    return _norm(doc[index].get_text())


def _upload(client, path: Path, name: str, category: str, scope_type: str = "general", scopes: list | None = None):
    data = {"file": (io.BytesIO(Path(path).read_bytes()), name), "name": name, "category": category, "scope_type": scope_type, "sync": "1"}
    if scopes:
        data["scopes"] = json.dumps(scopes)
    r = client.post("/api/materials/import", data=data, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["materials"][0]


def _setup(client, samples):
    r = client.post(
        "/api/onboarding/complete",
        json={
            "fields": {
                "name": "林知夏", "undergrad_school": "示例大学", "major": "计算机科学与技术", "grade": "2023级",
                "rank": "5", "rank_total": "120", "cet4": "610", "cet6": "560", "qualification": "已确定具备",
                "research": "参与省级大创项目", "competitions": "ACM 区域赛银奖", "interests": "人工智能", "region_pref": "上海、浙江",
            }
        },
    )
    assert r.status_code == 200
    transcript = _upload(client, samples["transcript"], "成绩单.pdf", "成绩单")
    assert transcript["scope_type"] == "general"
    return transcript


def _make_hierarchy(client):
    a = client.post("/api/schools", json={"name": "甲大学", "region": "上海"}).get_json()["id"]
    b = client.post("/api/schools", json={"name": "乙大学", "region": "浙江"}).get_json()["id"]
    a_c1 = client.post("/api/colleges", json={"school_id": a, "name": "计算机学院"}).get_json()["id"]
    a_c2 = client.post("/api/colleges", json={"school_id": a, "name": "软件学院"}).get_json()["id"]
    b_c1 = client.post("/api/colleges", json={"school_id": b, "name": "信息学院"}).get_json()["id"]
    a_p1 = client.post("/api/programs", json={"college_id": a_c1, "name": "计算机科学与技术"}).get_json()["id"]
    a_p2 = client.post("/api/programs", json={"college_id": a_c1, "name": "人工智能"}).get_json()["id"]
    a_p3 = client.post("/api/programs", json={"college_id": a_c2, "name": "软件工程"}).get_json()["id"]
    b_p1 = client.post("/api/programs", json={"college_id": b_c1, "name": "计算机科学与技术"}).get_json()["id"]
    return {"A": a, "B": b, "a_c1": a_c1, "a_c2": a_c2, "b_c1": b_c1, "a_p1": a_p1, "a_p2": a_p2, "a_p3": a_p3, "b_p1": b_p1}


def _create_app(client, program_id: int, batch: str):
    r = client.post("/api/applications", json={"program_id": program_id, "batch": batch, "year": 2027})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["application"]


def test_scope_isolation_and_independent_order(client, samples, clean_db):
    transcript = _setup(client, samples)
    h = _make_hierarchy(client)
    stmt_a = _upload(client, samples["stmt_a"], "个人陈述-甲校.pdf", "个人陈述", "dedicated", [{"school_id": h["A"]}])
    stmt_b = _upload(client, samples["stmt_b"], "个人陈述-乙校.pdf", "个人陈述", "dedicated", [{"school_id": h["B"], "college_id": h["b_c1"]}])

    # 通用材料库里只有通用材料
    general = client.get("/api/materials?tab=general").get_json()["items"]
    assert [m["id"] for m in general] == [transcript["id"]]

    app1 = _create_app(client, h["a_p1"], "夏令营")
    app2 = _create_app(client, h["a_p2"], "夏令营")
    app3 = _create_app(client, h["a_p3"], "预推免")
    app4 = _create_app(client, h["b_p1"], "夏令营")

    # 选材器：甲校申请能看到通用 + 甲校专用；乙校申请看不到甲校专用
    p1 = client.get(f"/api/applications/{app1['id']}/picker").get_json()["items"]
    assert {m["id"] for m in p1} == {transcript["id"], stmt_a["id"]}
    p4 = client.get(f"/api/applications/{app4['id']}/picker").get_json()["items"]
    assert {m["id"] for m in p4} == {transcript["id"], stmt_b["id"]}
    # 同一学校另一个学院看不到绑定到乙校信息学院的专用材料
    p3 = client.get(f"/api/applications/{app3['id']}/picker").get_json()["items"]
    assert {m["id"] for m in p3} == {transcript["id"], stmt_a["id"]}

    # 搜索：学校上下文里不出现其他学校的专用材料
    s_b = client.get(f"/api/materials?tab=all&school_id={h['B']}").get_json()["items"]
    assert stmt_a["id"] not in {m["id"] for m in s_b}
    s_a = client.get(f"/api/materials?tab=all&school_id={h['A']}").get_json()["items"]
    assert stmt_b["id"] not in {m["id"] for m in s_a}
    s_q = client.get("/api/materials?tab=all&q=甲校").get_json()["items"]
    assert {m["id"] for m in s_q} == {stmt_a["id"]}
    # 乙校上下文里搜“陈述”只出现乙校的
    s_qb = client.get(f"/api/materials?tab=all&school_id={h['B']}&q=陈述").get_json()["items"]
    assert {m["id"] for m in s_qb} == {stmt_b["id"]}

    # 强行把乙校专用陈述加到甲校申请 → 拒绝
    r = client.post(f"/api/applications/{app1['id']}/items", json={"material_id": stmt_b["id"], "label": "个人陈述"})
    assert r.status_code == 403, r.get_json()

    # 共用成绩单：四个申请都引用同一份材料的同一版本
    items = {}
    for app in (app1, app2, app3, app4):
        t = client.post(f"/api/applications/{app['id']}/items", json={"material_id": transcript["id"], "label": "成绩单"}).get_json()["item"]
        items[app["id"]] = [t]
    s1 = client.post(f"/api/applications/{app1['id']}/items", json={"material_id": stmt_a["id"], "label": "个人陈述"}).get_json()["item"]
    s2 = client.post(f"/api/applications/{app2['id']}/items", json={"material_id": stmt_a["id"], "label": "个人陈述"}).get_json()["item"]
    items[app1["id"]].append(s1)
    items[app2["id"]].append(s2)

    # 排序独立：只改 app1，app2 的顺序不变
    r = client.put(f"/api/applications/{app1['id']}/items/order", json={"ids": [s1["id"], items[app1["id"]][0]["id"]]})
    assert r.status_code == 200
    order1 = [i["label"] for i in client.get(f"/api/applications/{app1['id']}").get_json()["application"]["items"]]
    order2 = [i["label"] for i in client.get(f"/api/applications/{app2['id']}").get_json()["application"]["items"]]
    assert order1 == ["个人陈述", "成绩单"]
    assert order2 == ["成绩单", "个人陈述"]
    # 成绩单仍然只有一份，三个申请共用
    assert client.get(f"/api/materials/{transcript['id']}").get_json()["material"]["used_by"] == 4


def test_preview_page_numbers_and_export(client, samples, clean_db):
    _setup(client, samples)
    h = _make_hierarchy(client)
    transcript = client.get("/api/materials?tab=general").get_json()["items"][0]
    stmt_a = _upload(client, samples["stmt_a"], "个人陈述-甲校.pdf", "个人陈述", "dedicated", [{"school_id": h["A"]}])
    app = _create_app(client, h["a_p1"], "夏令营")
    aid = app["id"]
    t_item = client.post(f"/api/applications/{aid}/items", json={"material_id": transcript["id"], "label": "成绩单"}).get_json()["item"]
    s_item = client.post(f"/api/applications/{aid}/items", json={"material_id": stmt_a["id"], "label": "个人陈述"}).get_json()["item"]

    pv = client.post(f"/api/applications/{aid}/preview").get_json()
    assert pv["valid"], pv["validation"]
    assert pv["page_count"] == 5  # 封面 1 + 目录 1 + 成绩单 2 + 陈述 1
    starts = {i["label"]: i["start_page"] for i in pv["items"]}
    assert starts == {"成绩单": 3, "个人陈述": 5}
    assert [(e["label"], e["start_page"]) for e in pv["entries"]] == [("成绩单", 3), ("个人陈述", 5)]

    # 拖动：陈述移到成绩单之前 → 起始页 5 → 3
    r = client.put(f"/api/applications/{aid}/items/order", json={"ids": [s_item["id"], t_item["id"]]})
    assert r.status_code == 200
    pv2 = client.post(f"/api/applications/{aid}/preview").get_json()
    starts2 = {i["label"]: i["start_page"] for i in pv2["items"]}
    assert starts2 == {"个人陈述": 3, "成绩单": 4}
    assert pv2["page_count"] == 5

    # 预览 PDF 与目录一致
    pdf = client.get(f"/api/applications/{aid}/preview.pdf")
    assert pdf.status_code == 200
    doc = pymupdf.open(stream=pdf.data, filetype="pdf")
    assert doc.page_count == 5
    assert "STATEMENT-A" in _page_text(doc, 2)  # 物理第 3 页是陈述
    assert "TRANSCRIPT-PAGE-1" in _page_text(doc, 3)
    assert "TRANSCRIPT-PAGE-2" in _page_text(doc, 4)
    toc_text = _page_text(doc, 1)
    assert "个人陈述" in toc_text and "成绩单" in toc_text
    doc.close()

    # 导出：直接使用最后预览的版本
    ex = client.post(f"/api/applications/{aid}/export", json={"mode": "pdf"}).get_json()
    assert ex["valid"] and ex["reused_preview"] is True
    dl = client.get(ex["download"])
    assert dl.status_code == 200
    edoc = pymupdf.open(stream=dl.data, filetype="pdf")
    assert edoc.page_count == 5
    assert "STATEMENT-A" in _page_text(edoc, 2)
    assert "个人陈述" in _page_text(edoc, 1) and "3" in _page_text(edoc, 1)
    edoc.close()

    # ZIP 导出前的目录结构与文件名检查
    chk = client.post(f"/api/applications/{aid}/export", json={"mode": "originals_zip", "check_only": True}).get_json()
    assert chk["valid"], chk["validation"]
    names = [f["path"] for f in chk["files"]]
    assert len(names) == 2 and all("申请材料/" in n for n in names)
    assert names[0].endswith("01_个人陈述_林知夏_甲大学.pdf")  # 默认命名规则：{序号}_{材料名}_{姓名}_{学校}
    z = client.post(f"/api/applications/{aid}/export", json={"mode": "originals_zip"}).get_json()
    assert z["valid"]
    zf = zipfile.ZipFile(io.BytesIO(client.get(z["download"]).data))
    assert sorted(zf.namelist()) == sorted(names)

    # 合成 PDF 再压成 ZIP
    pz = client.post(f"/api/applications/{aid}/export", json={"mode": "pdf_zip"}).get_json()
    assert pz["valid"]
    zf2 = zipfile.ZipFile(io.BytesIO(client.get(pz["download"]).data))
    assert len(zf2.namelist()) == 1 and zf2.namelist()[0].endswith(".pdf")


def test_page_limit_lock_and_naming_errors(client, samples, clean_db):
    _setup(client, samples)
    h = _make_hierarchy(client)
    transcript = client.get("/api/materials?tab=general").get_json()["items"][0]
    stmt_a = _upload(client, samples["stmt_a"], "个人陈述-甲校.pdf", "个人陈述", "dedicated", [{"school_id": h["A"]}])
    form = _upload(client, samples["form"], "申请表.pdf", "申请表", "general")
    app = _create_app(client, h["a_p1"], "夏令营")
    aid = app["id"]
    t_item = client.post(f"/api/applications/{aid}/items", json={"material_id": transcript["id"], "label": "成绩单"}).get_json()["item"]
    f_item = client.post(f"/api/applications/{aid}/items", json={"material_id": form["id"], "label": "申请表", "locked": True, "page_range": "1"}).get_json()["item"]
    s_item = client.post(f"/api/applications/{aid}/items", json={"material_id": stmt_a["id"], "label": "个人陈述"}).get_json()["item"]
    missing_item = client.post(f"/api/applications/{aid}/items", json={"label": "排名证明", "required": True}).get_json()["item"]

    pv = client.post(f"/api/applications/{aid}/preview").get_json()
    codes = {v["code"] for v in pv["validation"]}
    assert "missing" in codes
    assert any("缺少必交材料：排名证明" in v["message"] for v in pv["validation"])
    # 申请表锁定为首页且只取第 1 页
    assert pv["items"][0]["label"] == "申请表" and pv["items"][0]["page_count"] == 1

    # 不能把其他材料排到锁定的申请表前面
    r = client.put(f"/api/applications/{aid}/items/order", json={"ids": [s_item["id"], f_item["id"], t_item["id"], missing_item["id"]]})
    assert r.status_code == 400 and "锁定" in r.get_json()["error"]

    # 总页数超限
    client.patch(f"/api/applications/{aid}", json={"max_total_pages": 4})
    pv2 = client.post(f"/api/applications/{aid}/preview").get_json()
    assert any(v["code"] == "over_pages_total" and v["message"] == "本申请限 4 页，当前 6 页" for v in pv2["validation"])  # 封面 1 + 目录 1 + 申请表 1 + 成绩单 2 + 陈述 1
    ex = client.post(f"/api/applications/{aid}/export", json={"mode": "pdf"})
    assert ex.status_code == 409
    assert any(v["fix"]["type"] == "layout" for v in ex.get_json()["validation"])

    # 补传缺失材料后错误消失
    data = {"file": (io.BytesIO(Path(samples["transcript"]).read_bytes()), "排名证明.pdf"), "name": "排名证明", "scope_type": "dedicated", "sync": "1"}
    r = client.post(f"/api/applications/{aid}/items/{missing_item['id']}/upload", data=data, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    client.patch(f"/api/applications/{aid}", json={"max_total_pages": None})
    pv3 = client.post(f"/api/applications/{aid}/preview").get_json()
    assert pv3["valid"], pv3["validation"]

    # 文件重名：两个清单项用同一命名规则且去掉序号 → 重名错误
    client.patch(f"/api/applications/{aid}/items/{t_item['id']}", json={"naming_rule": "成绩单"})
    client.patch(f"/api/applications/{aid}/items/{s_item['id']}", json={"naming_rule": "成绩单", "label": "成绩单"})
    chk = client.post(f"/api/applications/{aid}/export", json={"mode": "originals_zip", "check_only": True}).get_json()
    assert any(v["code"] == "duplicate_name" for v in chk["validation"])

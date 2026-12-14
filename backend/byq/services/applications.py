"""申请层级（学校 → 学院 → 方向/项目 → 本次申请）、填报字段、材料清单。"""
from __future__ import annotations

import re
from typing import Any

from .. import db
from . import materials as mat_svc
from . import pdf_assembly
from .notices import material_category, notice_dict

BATCHES = ["夏令营", "预推免", "正式填报", "复试", "其他"]
STATUSES = ["准备中", "已提交", "已入营", "未入营", "复试中", "待录取", "已确认", "已放弃"]
STAGES = ["本校推免资格准备", "夏令营", "预推免", "正式填报", "复试", "待录取确认", "归档"]


# ---------------------------------------------------------------- 层级


def ensure_school(name: str, region: str = "", tags: list[str] | None = None, website: str = "") -> int:
    name = name.strip()
    row = db.q1("SELECT id FROM schools WHERE name=?", (name,))
    if row:
        if region or tags or website:
            db.execute(
                "UPDATE schools SET region=COALESCE(NULLIF(?,''), region), tags=COALESCE(NULLIF(?,''), tags), website=COALESCE(NULLIF(?,''), website) WHERE id=?",
                (region, db.jdumps(tags) if tags else "", website, row["id"]),
            )
        return row["id"]
    return db.execute("INSERT INTO schools(name, region, tags, website, created_at) VALUES(?,?,?,?,?)", (name, region, db.jdumps(tags or []), website, db.now_iso()))


def ensure_college(school_id: int, name: str) -> int:
    name = name.strip()
    row = db.q1("SELECT id FROM colleges WHERE school_id=? AND name=?", (school_id, name))
    if row:
        return row["id"]
    return db.execute("INSERT INTO colleges(school_id, name) VALUES(?,?)", (school_id, name))


def ensure_program(college_id: int, name: str, discipline: str = "") -> int:
    name = name.strip()
    row = db.q1("SELECT id FROM programs WHERE college_id=? AND name=?", (college_id, name))
    if row:
        return row["id"]
    return db.execute("INSERT INTO programs(college_id, name, discipline) VALUES(?,?,?)", (college_id, name, discipline or name))


def tree() -> list[dict]:
    schools = db.q("SELECT * FROM schools ORDER BY name")
    out = []
    for s in schools:
        s["tags"] = db.jloads(s.get("tags"), [])
        colleges = db.q("SELECT * FROM colleges WHERE school_id=? ORDER BY name", (s["id"],))
        for c in colleges:
            programs = db.q("SELECT * FROM programs WHERE college_id=? ORDER BY name", (c["id"],))
            for p in programs:
                apps = db.q("SELECT * FROM applications WHERE program_id=? ORDER BY created_at DESC, id DESC", (p["id"],))
                for a in apps:
                    a["missing"] = db.q1(
                        "SELECT COUNT(*) AS n FROM application_items WHERE application_id=? AND required=1 AND version_id IS NULL",
                        (a["id"],),
                    )["n"]
                    a["item_count"] = db.q1("SELECT COUNT(*) AS n FROM application_items WHERE application_id=?", (a["id"],))["n"]
                p["applications"] = apps
            c["programs"] = programs
        s["colleges"] = colleges
        out.append(s)
    return out


# ---------------------------------------------------------------- 字段


def default_fields(profile: dict) -> list[dict]:
    spec = [
        ("姓名", profile.get("name", ""), 1, ""),
        ("本科院校", profile.get("undergrad_school", ""), 1, ""),
        ("本科专业", profile.get("major", ""), 1, ""),
        ("年级", profile.get("grade", ""), 0, "如 2023 级"),
        ("成绩排名", profile.get("rank", ""), 1, "如 5/120"),
        ("绩点 / GPA", profile.get("gpa", ""), 0, ""),
        ("英语四级", profile.get("cet4", ""), 0, ""),
        ("英语六级", profile.get("cet6", ""), 0, ""),
        ("推免资格", profile.get("qualification", ""), 1, ""),
        ("手机", profile.get("phone", ""), 1, ""),
        ("邮箱", profile.get("email", ""), 1, ""),
        ("科研经历", profile.get("research", ""), 0, "简述课题、角色与成果"),
        ("竞赛获奖", profile.get("competitions", ""), 0, ""),
        ("意向导师", profile.get("advisor", ""), 0, ""),
        ("备注", "", 0, ""),
    ]
    return [{"label": a, "value": b, "required": c, "hint": d} for a, b, c, d in spec]


def _add_fields(app_id: int, fields: list[dict]) -> None:
    for i, f in enumerate(fields):
        db.execute(
            "INSERT INTO application_fields(application_id, label, value, required, hint, sort_order) VALUES(?,?,?,?,?,?)",
            (app_id, f["label"], f.get("value", ""), int(f.get("required", 0)), f.get("hint", ""), i),
        )


# ---------------------------------------------------------------- 申请


def app_ctx(app_id: int) -> dict:
    row = db.q1(
        """SELECT a.*, p.name AS program_name, p.id AS program_id, c.name AS college_name, c.id AS college_id,
                  s.name AS school_name, s.id AS school_id, s.region AS school_region
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           WHERE a.id=?""",
        (app_id,),
    )
    if not row:
        raise LookupError("申请不存在")
    return row


def item_dict(row: dict, app: dict | None = None) -> dict:
    out = dict(row)
    out["required"] = bool(row.get("required"))
    out["locked"] = bool(row.get("locked"))
    if row.get("material_id"):
        m = db.q1("SELECT * FROM materials WHERE id=?", (row["material_id"],))
        if m:
            out["material_name"] = m["name"]
            out["material_category"] = m["category"]
            out["scope_type"] = m["scope_type"]
            out["scope_label"] = mat_svc.scope_label(mat_svc.scopes_of(m["id"]))
            out["current_version_id"] = m.get("current_version_id")
    if row.get("version_id"):
        v = db.q1("SELECT * FROM material_versions WHERE id=?", (row["version_id"],))
        if v:
            out.update(
                {
                    "original_name": v["original_name"],
                    "ext": v["ext"],
                    "size": v["size"],
                    "version_no": v["version_no"],
                    "page_count": v["page_count"],
                    "converted": bool(v.get("converted_path")),
                    "converted_path": v.get("converted_path") or "",
                    "file_path": v.get("file_path") or "",
                    "has_newer_version": bool(out.get("current_version_id") and out["current_version_id"] != v["id"]),
                }
            )
    if app is not None and row.get("material_id"):
        m = mat_svc.get_material(row["material_id"])
        out["allowed"] = bool(m and mat_svc.allowed_for_application(m, app))
    return out


def get_application(app_id: int) -> dict:
    app = app_ctx(app_id)
    app["layout"] = pdf_assembly.merge_layout(db.jloads(app.get("layout"), {}))
    app["fields"] = db.q("SELECT * FROM application_fields WHERE application_id=? ORDER BY sort_order, id", (app_id,))
    for f in app["fields"]:
        f["required"] = bool(f["required"])
    items = db.q("SELECT * FROM application_items WHERE application_id=? ORDER BY sort_order, id", (app_id,))
    app["items"] = [item_dict(i, app) for i in items]
    app["events"] = db.q("SELECT * FROM events WHERE application_id=? ORDER BY starts_at", (app_id,))
    for e in app["events"]:
        e["is_official"] = bool(e["is_official"])
        e["done"] = bool(e["done"])
        e["remind_offsets"] = db.jloads(e.get("remind_offsets"), [])
    app["exports"] = db.q("SELECT * FROM application_exports WHERE application_id=? ORDER BY id DESC LIMIT 20", (app_id,))
    if app.get("notice_id"):
        n = db.q1("SELECT * FROM notices WHERE id=?", (app["notice_id"],))
        app["notice"] = notice_dict(n) if n else None
    app["missing_required"] = [i["label"] for i in app["items"] if i["required"] and not i.get("version_id")]
    app["title"] = app.get("title") or f"{app['school_name']} {app['college_name']} {app['program_name']} {app['batch']}"
    return app


def create_application(data: dict) -> dict:
    school_id = data.get("school_id") or ensure_school(data.get("school_name", ""), data.get("region", ""), data.get("tags"))
    if not school_id:
        raise ValueError("必须指定学校")
    college_id = data.get("college_id") or ensure_college(school_id, data.get("college_name") or "（待确认学院）")
    program_id = data.get("program_id") or ensure_program(college_id, data.get("program_name") or "（待确认方向）", data.get("discipline", ""))
    batch = data.get("batch") or "其他"
    if batch not in BATCHES:
        raise ValueError("未知的申请批次")
    app_id = db.execute(
        """INSERT INTO applications(program_id, batch, year, status, title, notice_id, apply_start, deadline, entry_url, notes,
           layout, max_total_pages, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            program_id, batch, data.get("year"), data.get("status", "准备中"), data.get("title", ""), data.get("notice_id"),
            data.get("apply_start"), data.get("deadline"), data.get("entry_url", ""), data.get("notes", ""),
            db.jdumps(pdf_assembly.default_layout()), data.get("max_total_pages"), db.now_iso(), db.now_iso(),
        ),
    )
    _add_fields(app_id, data.get("fields") or default_fields(data.get("profile") or {}))
    return get_application(app_id)


def create_from_notice(notice_id: int, batch: str | None = None, year: int | None = None) -> dict:
    row = db.q1("SELECT * FROM notices WHERE id=?", (notice_id,))
    if not row:
        raise LookupError("通知不存在")
    n = notice_dict(row)
    if not n["school"]:
        raise ValueError("该通知没有识别到学校，无法自动建立申请，请手动创建")
    src = db.q1("SELECT * FROM sources WHERE id=?", (n["source_id"],)) if n.get("source_id") else None
    school_id = ensure_school(n["school"], n.get("region") or (src["region"] if src else ""), db.jloads(src["tags"], []) if src else [])
    college_id = ensure_college(school_id, n["college"] or "（待确认学院）")
    program_id = ensure_program(college_id, n["program"] or "（待确认方向）", n["program"] or "")
    stage = n.get("stage")
    batch = batch or (stage if stage in BATCHES else "其他")
    text = n.get("raw_text") or ""
    m = re.search(r"(?:不超过|限|至多)\s*(\d{1,3})\s*页", text)
    max_pages = int(m.group(1)) if m else None
    from .profile_extract import profile

    app = create_application(
        {
            "school_id": school_id,
            "college_id": college_id,
            "program_id": program_id,
            "batch": batch,
            "year": year or n.get("year"),
            "notice_id": notice_id,
            "apply_start": n.get("apply_start"),
            "deadline": n.get("apply_end"),
            "entry_url": n.get("entry_url") or n["url"],
            "notes": f"来自通知：{n['title']}\n{n.get('summary', '')}",
            "max_total_pages": max_pages,
            "profile": profile(),
        }
    )
    for i, label in enumerate(n.get("materials") or []):
        optional = bool(re.search(r"选交|可选|非必须|如有", label))
        fmt = "PDF" if "pdf" in label.lower() else ""
        size = re.search(r"(\d+(?:\.\d+)?)\s*(?:M|MB|兆)", label, re.I)
        pages = re.search(r"(\d{1,3})\s*页", label)
        db.execute(
            """INSERT INTO application_items(application_id, material_id, version_id, label, required, format_req, max_size_mb, max_pages,
               sort_order, status, note) VALUES(?,NULL,NULL,?,?,?,?,?,?,'missing',?)""",
            (
                app["id"], label[:60], 0 if optional else 1, fmt, float(size.group(1)) if size else None,
                int(pages.group(1)) if pages else None, i, material_category(label),
            ),
        )
    # 报名节点写入日程
    if n.get("apply_end"):
        db.execute(
            """INSERT INTO events(application_id, notice_id, kind, title, starts_at, is_official, remind_offsets, source_url, note, created_at, updated_at)
               VALUES(?,?,?,?,?,1,?,?,?,?,?)""",
            (
                app["id"], notice_id, "报名截止", f"{n['school']}{n['college']} {batch}报名截止", n["apply_end"] + "T23:59",
                db.jdumps([1440, 60]), n["url"], ("官网未注明具体时间，按当日 23:59 提醒" if n.get("deadline_time_note") else ""), db.now_iso(), db.now_iso(),
            ),
        )
    if n.get("apply_start"):
        db.execute(
            """INSERT INTO events(application_id, notice_id, kind, title, starts_at, is_official, remind_offsets, source_url, note, created_at, updated_at)
               VALUES(?,?,?,?,?,1,?,?,?,?,?)""",
            (app["id"], notice_id, "报名开始", f"{n['school']}{n['college']} {batch}开始报名", n["apply_start"] + "T09:00", db.jdumps([60]), n["url"], "", db.now_iso(), db.now_iso()),
        )
    return get_application(app["id"])


def update_application(app_id: int, data: dict) -> dict:
    app_ctx(app_id)
    allowed = ("batch", "year", "status", "title", "deadline", "apply_start", "entry_url", "notes", "max_total_pages", "archived", "outcome")
    sets, params = [], []
    for f in allowed:
        if f in data:
            sets.append(f"{f}=?")
            params.append(data[f])
    if "layout" in data:
        sets.append("layout=?")
        params.append(db.jdumps(pdf_assembly.merge_layout(data["layout"])))
    if sets:
        sets.append("updated_at=?")
        params.append(db.now_iso())
        params.append(app_id)
        db.execute(f"UPDATE applications SET {', '.join(sets)} WHERE id=?", params)
    return get_application(app_id)


def delete_application(app_id: int) -> None:
    db.execute("DELETE FROM events WHERE application_id=?", (app_id,))
    db.execute("DELETE FROM applications WHERE id=?", (app_id,))


# ---------------------------------------------------------------- 清单项


def add_item(app_id: int, data: dict) -> dict:
    app = app_ctx(app_id)
    material_id = data.get("material_id")
    version_id = data.get("version_id")
    if material_id:
        m = mat_svc.get_material(int(material_id))
        if not m:
            raise LookupError("材料不存在")
        if not mat_svc.allowed_for_application(m, app):
            raise PermissionError("该材料是其他学校的专用材料，不能用于本申请")
        version_id = version_id or m.get("current_version_id")
    n = db.q1("SELECT COALESCE(MAX(sort_order), -1) AS m FROM application_items WHERE application_id=?", (app_id,))
    locked = int(bool(data.get("locked")))
    order = (n["m"] if n else -1) + 1
    if locked:
        db.execute("UPDATE application_items SET sort_order=sort_order+1 WHERE application_id=?", (app_id,))
        order = 0
    iid = db.execute(
        """INSERT INTO application_items(application_id, material_id, version_id, label, required, format_req, naming_rule,
           max_size_mb, max_pages, page_range, sort_order, locked, status, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            app_id, material_id, version_id, (data.get("label") or (m["name"] if material_id else "未命名材料"))[:80],
            int(bool(data.get("required", True))), data.get("format_req", ""), data.get("naming_rule", ""),
            data.get("max_size_mb"), data.get("max_pages"), data.get("page_range", ""), order, locked,
            "ready" if version_id else "missing", data.get("note", ""),
        ),
    )
    db.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))
    row = db.q1("SELECT * FROM application_items WHERE id=?", (iid,))
    return item_dict(row, app)


def update_item(app_id: int, item_id: int, data: dict) -> dict:
    app = app_ctx(app_id)
    row = db.q1("SELECT * FROM application_items WHERE id=? AND application_id=?", (item_id, app_id))
    if not row:
        raise LookupError("清单项不存在")
    if "material_id" in data and data["material_id"]:
        m = mat_svc.get_material(int(data["material_id"]))
        if not m:
            raise LookupError("材料不存在")
        if not mat_svc.allowed_for_application(m, app):
            raise PermissionError("该材料是其他学校的专用材料，不能用于本申请")
    if "version_id" in data and data["version_id"]:
        v = db.q1("SELECT * FROM material_versions WHERE id=?", (data["version_id"],))
        if not v:
            raise LookupError("文件版本不存在")
        if row.get("material_id") and v["material_id"] != row["material_id"]:
            # 切换到另一个材料
            m = mat_svc.get_material(v["material_id"])
            if m and not mat_svc.allowed_for_application(m, app):
                raise PermissionError("该材料是其他学校的专用材料，不能用于本申请")
            data["material_id"] = v["material_id"]
    allowed = ("material_id", "version_id", "label", "required", "format_req", "naming_rule", "max_size_mb", "max_pages", "page_range", "locked", "note")
    sets, params = [], []
    for f in allowed:
        if f in data:
            sets.append(f"{f}=?")
            params.append(int(data[f]) if f in ("required", "locked") and data[f] is not None else data[f])
    if sets:
        params += [item_id, app_id]
        db.execute(f"UPDATE application_items SET {', '.join(sets)} WHERE id=? AND application_id=?", params)
    row = db.q1("SELECT * FROM application_items WHERE id=?", (item_id,))
    if not row.get("version_id"):
        db.execute("UPDATE application_items SET status='missing' WHERE id=?", (item_id,))
    else:
        db.execute("UPDATE application_items SET status='ready', missing_reason='' WHERE id=?", (item_id,))
    db.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))
    return item_dict(db.q1("SELECT * FROM application_items WHERE id=?", (item_id,)), app)


def delete_item(app_id: int, item_id: int) -> None:
    db.execute("DELETE FROM application_items WHERE id=? AND application_id=?", (item_id, app_id))
    db.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))


def reorder_items(app_id: int, ordered_ids: list[int]) -> dict:
    rows = db.q("SELECT id, locked, label FROM application_items WHERE application_id=? ORDER BY sort_order, id", (app_id,))
    have = {r["id"]: r for r in rows}
    if set(ordered_ids) != set(have) or len(ordered_ids) != len(rows):
        raise ValueError("排序列表必须包含本申请的全部清单项")
    seen_locked = False
    for i in ordered_ids:
        if have[i]["locked"]:
            seen_locked = True
        elif seen_locked:
            raise ValueError(f"「{next(r['label'] for r in rows if r['locked'])}」已锁定为首页，其他材料不能排到它前面")
    for order, iid in enumerate(ordered_ids):
        db.execute("UPDATE application_items SET sort_order=? WHERE id=?", (order, iid))
    db.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))
    return get_application(app_id)


def reorder_fields(app_id: int, ordered_ids: list[int]) -> dict:
    rows = db.q("SELECT id FROM application_fields WHERE application_id=?", (app_id,))
    have = {r["id"] for r in rows}
    if set(ordered_ids) != have:
        raise ValueError("排序列表必须包含本申请的全部填报字段")
    for order, fid in enumerate(ordered_ids):
        db.execute("UPDATE application_fields SET sort_order=? WHERE id=?", (order, fid))
    db.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))
    return get_application(app_id)


def add_field(app_id: int, data: dict) -> dict:
    n = db.q1("SELECT COALESCE(MAX(sort_order), -1) AS m FROM application_fields WHERE application_id=?", (app_id,))
    fid = db.execute(
        "INSERT INTO application_fields(application_id, label, value, required, hint, sort_order) VALUES(?,?,?,?,?,?)",
        (app_id, data.get("label", "新字段"), data.get("value", ""), int(bool(data.get("required"))), data.get("hint", ""), (n["m"] if n else -1) + 1),
    )
    return db.q1("SELECT * FROM application_fields WHERE id=?", (fid,)) or {}


def update_field(app_id: int, field_id: int, data: dict) -> dict:
    sets, params = [], []
    for f in ("label", "value", "required", "hint"):
        if f in data:
            sets.append(f"{f}=?")
            params.append(int(data[f]) if f == "required" else data[f])
    if sets:
        params += [field_id, app_id]
        db.execute(f"UPDATE application_fields SET {', '.join(sets)} WHERE id=? AND application_id=?", params)
    return db.q1("SELECT * FROM application_fields WHERE id=?", (field_id,)) or {}


def delete_field(app_id: int, field_id: int) -> None:
    db.execute("DELETE FROM application_fields WHERE id=? AND application_id=?", (field_id, app_id))


def picker(app_id: int, q: str = "") -> list[dict]:
    """选材器：通用材料 + 本申请有权使用的专用材料。"""
    app = app_ctx(app_id)
    mats = mat_svc.list_materials({"tab": "all", "application_id": app_id, "q": q})
    out = []
    for m in mats:
        cur = m.get("current") or {}
        out.append(
            {
                "id": m["id"],
                "name": m["name"],
                "category": m["category"],
                "scope_type": m["scope_type"],
                "scope_label": m["scope_label"],
                "version_id": cur.get("id"),
                "file_name": cur.get("original_name"),
                "ext": cur.get("ext"),
                "size": cur.get("size"),
                "page_count": cur.get("page_count"),
                "versions": [{"id": v["id"], "version_no": v["version_no"], "original_name": v["original_name"], "size": v["size"]} for v in m["versions"]],
            }
        )
    _ = app
    return out


def _unused() -> Any:
    return STATUSES

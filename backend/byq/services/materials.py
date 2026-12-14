"""材料库：导入、版本、通用/专用范围、选材器。

范围规则：
- 通用材料（scope_type=general）可用于任何申请。
- 专用材料绑定到 学校 /（学院）/（方向）。它不会出现在通用材料库、其他学校的搜索结果
  或选材器中；某个申请只能选取通用材料和本申请有权使用的专用材料。
"""
from __future__ import annotations

import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .. import config, db
from . import text_extract

CATEGORIES = ["成绩单", "排名证明", "个人陈述", "推荐信", "英语成绩", "获奖证书", "科研证明", "身份证明", "申请表", "简历", "其他"]

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="byq-text")


def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip()
    return name[:120] or "未命名"


def _material_dir(material_id: int) -> Path:
    return config.MATERIALS_DIR / f"m{material_id}"


def scopes_of(material_id: int) -> list[dict]:
    return db.q(
        """SELECT ms.*, s.name AS school_name, c.name AS college_name, p.name AS program_name
           FROM material_scopes ms
           JOIN schools s ON s.id=ms.school_id
           LEFT JOIN colleges c ON c.id=ms.college_id
           LEFT JOIN programs p ON p.id=ms.program_id
           WHERE ms.material_id=?""",
        (material_id,),
    )


def scope_label(scopes: list[dict]) -> str:
    if not scopes:
        return "通用"
    parts = []
    for s in scopes:
        t = s["school_name"]
        if s.get("college_name"):
            t += " · " + s["college_name"]
        if s.get("program_name"):
            t += " · " + s["program_name"]
        parts.append(t)
    return "；".join(parts)


def material_dict(row: dict, with_text: bool = False) -> dict:
    out = dict(row)
    sc = scopes_of(row["id"])
    out["scopes"] = sc
    out["scope_label"] = scope_label(sc)
    out["versions"] = db.q("SELECT * FROM material_versions WHERE material_id=? ORDER BY version_no DESC", (row["id"],))
    for v in out["versions"]:
        v["text_meta"] = db.jloads(v.get("text_meta"), {})
        if not with_text:
            v["text_content"] = (v.get("text_content") or "")[:200]
            v["text_len"] = len(db.q1("SELECT text_content FROM material_versions WHERE id=?", (v["id"],)).get("text_content") or "")
    cur = next((v for v in out["versions"] if v["id"] == row.get("current_version_id")), out["versions"][0] if out["versions"] else None)
    out["current"] = cur
    if cur:
        out["file_name"] = cur["original_name"]
        out["ext"] = cur["ext"]
        out["size"] = cur["size"]
        out["page_count"] = cur["page_count"]
        out["text_status"] = (cur.get("text_meta") or {}).get("status", "done")
        out["ocr_used"] = bool(cur.get("ocr_used"))
    used = db.q1(
        "SELECT COUNT(*) AS n FROM application_items WHERE material_id=? AND version_id IS NOT NULL", (row["id"],)
    )
    out["used_by"] = used["n"] if used else 0
    return out


def get_material(material_id: int, with_text: bool = False) -> dict | None:
    row = db.q1("SELECT * FROM materials WHERE id=?", (material_id,))
    return material_dict(row, with_text) if row else None


def allowed_for_application(material: dict, app_ctx: dict) -> bool:
    """app_ctx: {school_id, college_id, program_id}"""
    if material.get("scope_type") == "general":
        return True
    for s in material.get("scopes", []):
        if s["school_id"] != app_ctx["school_id"]:
            continue
        if s.get("college_id") and s["college_id"] != app_ctx["college_id"]:
            continue
        if s.get("program_id") and s["program_id"] != app_ctx["program_id"]:
            continue
        return True
    return False


def _app_ctx(application_id: int) -> dict | None:
    return db.q1(
        """SELECT a.id, p.id AS program_id, c.id AS college_id, s.id AS school_id, s.name AS school_name,
                  c.name AS college_name, p.name AS program_name
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           WHERE a.id=?""",
        (application_id,),
    )


def list_materials(filters: dict) -> list[dict]:
    sql = "SELECT * FROM materials WHERE 1=1"
    params: list[Any] = []
    tab = filters.get("tab") or "general"
    if tab == "general":
        sql += " AND scope_type='general'"
    elif tab == "dedicated":
        sql += " AND scope_type='dedicated'"
    if filters.get("category"):
        sql += " AND category=?"
        params.append(filters["category"])
    sql += " ORDER BY updated_at DESC, id DESC"
    rows = [material_dict(r) for r in db.q(sql, params)]

    q = (filters.get("q") or "").strip().lower()
    school_id = filters.get("school_id")
    college_id = filters.get("college_id")
    program_id = filters.get("program_id")
    application_id = filters.get("application_id")
    ctx = _app_ctx(int(application_id)) if application_id else None

    out = []
    for m in rows:
        if ctx is not None:
            if not allowed_for_application(m, ctx):
                continue
        elif school_id:
            # 学校上下文中的搜索：其他学校的专用材料不出现
            sid = int(school_id)
            if m["scope_type"] == "dedicated":
                ok = False
                for s in m["scopes"]:
                    if s["school_id"] != sid:
                        continue
                    if s.get("college_id") and college_id and s["college_id"] != int(college_id):
                        continue
                    if s.get("program_id") and program_id and s["program_id"] != int(program_id):
                        continue
                    ok = True
                    break
                if not ok:
                    continue
        if q:
            hay = " ".join(
                [m["name"], m.get("category") or "", m.get("notes") or "", " ".join(v.get("original_name", "") for v in m["versions"])]
            ).lower()
            text_hit = False
            if not hay or q not in hay:
                for v in m["versions"]:
                    t = db.q1("SELECT text_content FROM material_versions WHERE id=?", (v["id"],))
                    if t and q in (t.get("text_content") or "").lower():
                        text_hit = True
                        break
            if q not in hay and not text_hit:
                continue
        out.append(m)
    return out


def _extract_async(version_id: int) -> None:
    v = db.q1("SELECT * FROM material_versions WHERE id=?", (version_id,))
    if not v:
        return
    try:
        res = text_extract.extract_text(v["file_path"])
        pages = res.get("pages", [])
        text = "\n\n".join(p.get("text", "") for p in pages if p.get("text"))
        offsets = []
        pos = 0
        for p in pages:
            t = p.get("text", "")
            offsets.append({"index": p["index"], "ocr": bool(p.get("ocr")), "start": pos, "end": pos + len(t)})
            pos += len(t) + 2
        meta = {"status": "done", "pages": offsets, "error": res.get("error", "")}
        db.execute(
            "UPDATE material_versions SET text_content=?, ocr_used=?, page_count=COALESCE(?, page_count), text_meta=? WHERE id=?",
            (text, 1 if res.get("ocr_used") else 0, res.get("page_count"), db.jdumps(meta), version_id),
        )
    except Exception as e:  # noqa: BLE001
        db.execute("UPDATE material_versions SET text_meta=? WHERE id=?", (db.jdumps({"status": "error", "error": str(e)}), version_id))


def _store_version(material_id: int, file_path: Path, original_name: str, note: str = "", sync: bool = False) -> int:
    ext = Path(original_name).suffix.lower()
    n = db.q1("SELECT COALESCE(MAX(version_no), 0) AS m FROM material_versions WHERE material_id=?", (material_id,))
    version_no = (n["m"] if n else 0) + 1
    size = file_path.stat().st_size
    pages = text_extract.page_count(file_path)
    sha = text_extract.file_sha256(file_path)
    vid = db.execute(
        """INSERT INTO material_versions(material_id, version_no, file_path, original_name, ext, size, page_count, sha256,
           text_content, ocr_used, text_meta, note, created_at) VALUES(?,?,?,?,?,?,?,?,'',0,?,?,?)""",
        (material_id, version_no, str(file_path), original_name, ext, size, pages, sha, db.jdumps({"status": "pending"}), note, db.now_iso()),
    )
    db.execute("UPDATE materials SET current_version_id=?, updated_at=? WHERE id=?", (vid, db.now_iso(), material_id))
    if sync:
        _extract_async(vid)
    else:
        _executor.submit(_extract_async, vid)
    return vid


def import_material(file_path: Path, original_name: str, name: str = "", category: str = "其他", scope_type: str = "general", scopes: list[dict] | None = None, notes: str = "", sync: bool = False) -> dict:
    """file_path 为已保存到临时目录的文件。"""
    if scope_type not in ("general", "dedicated"):
        raise ValueError("scope_type 必须是 general 或 dedicated")
    if scope_type == "dedicated" and not scopes:
        raise ValueError("专用材料必须绑定至少一所学校")
    mid = db.execute(
        "INSERT INTO materials(name, category, scope_type, notes, created_at, updated_at) VALUES(?,?,?,?,?,?)",
        (name.strip() or Path(original_name).stem, category, scope_type, notes, db.now_iso(), db.now_iso()),
    )
    if scope_type == "dedicated":
        for s in scopes or []:
            db.execute(
                "INSERT INTO material_scopes(material_id, school_id, college_id, program_id) VALUES(?,?,?,?)",
                (mid, int(s["school_id"]), int(s["college_id"]) if s.get("college_id") else None, int(s["program_id"]) if s.get("program_id") else None),
            )
    d = _material_dir(mid) / "v1"
    d.mkdir(parents=True, exist_ok=True)
    target = d / safe_name(original_name)
    shutil.move(str(file_path), str(target))
    _store_version(mid, target, original_name, note="首次导入", sync=sync)
    return get_material(mid) or {}


def add_version(material_id: int, file_path: Path, original_name: str, note: str = "", sync: bool = False) -> dict:
    m = db.q1("SELECT * FROM materials WHERE id=?", (material_id,))
    if not m:
        raise LookupError("材料不存在")
    n = db.q1("SELECT COALESCE(MAX(version_no), 0) AS m FROM material_versions WHERE material_id=?", (material_id,))
    d = _material_dir(material_id) / f"v{(n['m'] if n else 0) + 1}"
    d.mkdir(parents=True, exist_ok=True)
    target = d / safe_name(original_name)
    shutil.move(str(file_path), str(target))
    _store_version(material_id, target, original_name, note=note, sync=sync)
    return get_material(material_id) or {}


def update_material(material_id: int, data: dict) -> dict:
    m = db.q1("SELECT * FROM materials WHERE id=?", (material_id,))
    if not m:
        raise LookupError("材料不存在")
    for f in ("name", "category", "notes"):
        if f in data:
            db.execute(f"UPDATE materials SET {f}=?, updated_at=? WHERE id=?", (data[f], db.now_iso(), material_id))
    if "scopes" in data or "scope_type" in data:
        scope_type = data.get("scope_type", m["scope_type"])
        scopes = data.get("scopes") or []
        if scope_type == "dedicated" and not scopes:
            raise ValueError("专用材料必须绑定至少一所学校")
        db.execute("DELETE FROM material_scopes WHERE material_id=?", (material_id,))
        db.execute("UPDATE materials SET scope_type=?, updated_at=? WHERE id=?", (scope_type, db.now_iso(), material_id))
        if scope_type == "dedicated":
            for s in scopes:
                db.execute(
                    "INSERT INTO material_scopes(material_id, school_id, college_id, program_id) VALUES(?,?,?,?)",
                    (material_id, int(s["school_id"]), int(s["college_id"]) if s.get("college_id") else None, int(s["program_id"]) if s.get("program_id") else None),
                )
    return get_material(material_id) or {}


def delete_material(material_id: int) -> None:
    m = db.q1("SELECT * FROM materials WHERE id=?", (material_id,))
    if not m:
        return
    db.execute("UPDATE application_items SET material_id=NULL, version_id=NULL, status='missing', missing_reason='材料已从材料库删除' WHERE material_id=?", (material_id,))
    db.execute("DELETE FROM materials WHERE id=?", (material_id,))
    shutil.rmtree(_material_dir(material_id), ignore_errors=True)


def version_file(version_id: int) -> dict | None:
    return db.q1("SELECT * FROM material_versions WHERE id=?", (version_id,))


def material_text(material_id: int, version_id: int | None = None, limit: int = 6000) -> dict:
    m = db.q1("SELECT * FROM materials WHERE id=?", (material_id,))
    if not m:
        raise LookupError("材料不存在")
    if version_id:
        v = db.q1("SELECT * FROM material_versions WHERE id=? AND material_id=?", (version_id, material_id))
    else:
        v = db.q1("SELECT * FROM material_versions WHERE material_id=? ORDER BY version_no DESC LIMIT 1", (material_id,))
    if not v:
        return {"text": "", "truncated": False, "name": m["name"]}
    text = v.get("text_content") or ""
    return {
        "material_id": material_id,
        "version_id": v["id"],
        "name": m["name"],
        "original_name": v["original_name"],
        "text": text[:limit],
        "truncated": len(text) > limit,
        "text_len": len(text),
        "ocr_used": bool(v.get("ocr_used")),
    }


def wait_text_ready(timeout: float = 60.0) -> None:
    """测试/同步导入时等待后台解析完成。"""
    import time

    t0 = time.time()
    while time.time() - t0 < timeout:
        pending = db.q1("SELECT COUNT(*) AS n FROM material_versions WHERE json_extract(text_meta, '$.status')='pending'")
        if not pending or pending["n"] == 0:
            return
        time.sleep(0.2)


def _unused() -> None:
    _ = threading

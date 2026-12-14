"""多校申请：申请、填报字段、材料清单、排序、排版预览与导出。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from flask import request, send_file

from .. import config, db
from ..services import applications as svc
from ..services import materials as mat_svc
from ..services import pdf_assembly, profile_extract
from .common import ApiError, body, handle_errors, make_blueprint, ok
from .materials_api import _save_upload

bp = make_blueprint("applications", "/api")


@bp.get("/applications")
@handle_errors
def list_applications():
    rows = db.q(
        """SELECT a.*, p.name AS program_name, c.name AS college_name, s.name AS school_name
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           ORDER BY a.archived, a.updated_at DESC"""
    )
    out = []
    for a in rows:
        a["missing_required"] = [r["label"] for r in db.q("SELECT label FROM application_items WHERE application_id=? AND required=1 AND version_id IS NULL", (a["id"],))]
        a["item_count"] = db.q1("SELECT COUNT(*) AS n FROM application_items WHERE application_id=?", (a["id"],))["n"]
        a["title"] = a.get("title") or f"{a['school_name']} {a['college_name']} {a['program_name']} {a['batch']}"
        out.append(a)
    return ok({"items": out, "batches": svc.BATCHES, "statuses": svc.STATUSES})


@bp.post("/applications")
@handle_errors
def create_application():
    data = body()
    data.setdefault("profile", profile_extract.profile())
    return ok({"application": svc.create_application(data)})


@bp.get("/applications/<int:app_id>")
@handle_errors
def get_application(app_id: int):
    return ok({"application": svc.get_application(app_id), "default_layout": pdf_assembly.default_layout(), "cover_fields": pdf_assembly.COVER_FIELDS})


@bp.patch("/applications/<int:app_id>")
@handle_errors
def patch_application(app_id: int):
    return ok({"application": svc.update_application(app_id, body())})


@bp.delete("/applications/<int:app_id>")
@handle_errors
def remove_application(app_id: int):
    svc.delete_application(app_id)
    return ok()


# ---- 填报字段


@bp.post("/applications/<int:app_id>/fields")
@handle_errors
def add_field(app_id: int):
    return ok({"field": svc.add_field(app_id, body())})


@bp.patch("/applications/<int:app_id>/fields/<int:field_id>")
@handle_errors
def patch_field(app_id: int, field_id: int):
    return ok({"field": svc.update_field(app_id, field_id, body())})


@bp.delete("/applications/<int:app_id>/fields/<int:field_id>")
@handle_errors
def remove_field(app_id: int, field_id: int):
    svc.delete_field(app_id, field_id)
    return ok()


@bp.put("/applications/<int:app_id>/fields/order")
@handle_errors
def reorder_fields(app_id: int):
    ids = body().get("ids") or []
    return ok({"application": svc.reorder_fields(app_id, [int(i) for i in ids])})


# ---- 材料清单


@bp.post("/applications/<int:app_id>/items")
@handle_errors
def add_item(app_id: int):
    return ok({"item": svc.add_item(app_id, body())})


@bp.patch("/applications/<int:app_id>/items/<int:item_id>")
@handle_errors
def patch_item(app_id: int, item_id: int):
    return ok({"item": svc.update_item(app_id, item_id, body())})


@bp.delete("/applications/<int:app_id>/items/<int:item_id>")
@handle_errors
def remove_item(app_id: int, item_id: int):
    svc.delete_item(app_id, item_id)
    return ok()


@bp.put("/applications/<int:app_id>/items/order")
@handle_errors
def reorder_items(app_id: int):
    ids = body().get("ids") or []
    return ok({"application": svc.reorder_items(app_id, [int(i) for i in ids])})


@bp.get("/applications/<int:app_id>/picker")
@handle_errors
def picker(app_id: int):
    return ok({"items": svc.picker(app_id, request.args.get("q", ""))})


@bp.post("/applications/<int:app_id>/items/<int:item_id>/upload")
@handle_errors
def upload_for_item(app_id: int, item_id: int):
    """补传：为清单项上传新文件。可选择作为通用材料，或绑定到本申请的学校（专用）。"""
    app = svc.app_ctx(app_id)
    row = db.q1("SELECT * FROM application_items WHERE id=? AND application_id=?", (item_id, app_id))
    if not row:
        raise LookupError("清单项不存在")
    f = request.files.get("file")
    if not f:
        raise ValueError("请选择文件")
    tmp, original = _save_upload(f)
    scope_type = request.form.get("scope_type", "dedicated")
    name = request.form.get("name", "") or row["label"]
    category = request.form.get("category", "") or (row.get("note") or "其他")
    try:
        if row.get("material_id") and request.form.get("as_new_version") == "1":
            m = mat_svc.add_version(int(row["material_id"]), tmp, original, note=f"为申请「{app['school_name']}{app['college_name']}」替换", sync=request.form.get("sync") == "1")
        else:
            scopes = [{"school_id": app["school_id"], "college_id": app["college_id"], "program_id": app["program_id"]}] if scope_type == "dedicated" else []
            m = mat_svc.import_material(tmp, original, name=name, category=category, scope_type=scope_type, scopes=scopes, sync=request.form.get("sync") == "1")
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    item = svc.update_item(app_id, item_id, {"material_id": m["id"], "version_id": m.get("current_version_id")})
    return ok({"item": item, "material": m})


# ---- 排版预览与导出


@bp.route("/applications/<int:app_id>/preview", methods=["GET", "POST"])
@handle_errors
def build_preview(app_id: int):
    return ok(pdf_assembly.preview(app_id))


@bp.get("/applications/<int:app_id>/preview.pdf")
@handle_errors
def preview_pdf(app_id: int):
    state = db.get_setting(f"preview_state:{app_id}", {}) or {}
    path = Path(state.get("path", "")) if state.get("path") else None
    if not path or not path.exists():
        pdf_assembly.preview(app_id)
        state = db.get_setting(f"preview_state:{app_id}", {}) or {}
        path = Path(state.get("path", ""))
    if not path.exists():
        raise LookupError("预览文件不存在")
    return send_file(str(path), mimetype="application/pdf", conditional=True, max_age=0, download_name=f"申请材料预览-{app_id}.pdf")


@bp.post("/applications/<int:app_id>/export")
@handle_errors
def export_application(app_id: int):
    data = body()
    mode = data.get("mode") or "pdf"
    res = pdf_assembly.export(app_id, mode, check_only=bool(data.get("check_only")), force=bool(data.get("force")))
    if not res["valid"] and not res.get("check_only"):
        # 有错误时不允许导出；把校验结果随 409 返回，界面据此显示修正入口
        return ok(res), 409
    return ok(res)


@bp.get("/applications/<int:app_id>/exports")
@handle_errors
def list_exports(app_id: int):
    rows = db.q("SELECT * FROM application_exports WHERE application_id=? ORDER BY id DESC LIMIT 30", (app_id,))
    for r in rows:
        r["meta"] = db.jloads(r.get("meta"), {})
        r["exists"] = Path(r["file_path"]).exists()
    return ok({"items": rows})


@bp.get("/exports/<int:export_id>/download")
@handle_errors
def download_export(export_id: int):
    row = db.q1("SELECT * FROM application_exports WHERE id=?", (export_id,))
    if not row:
        raise LookupError("导出记录不存在")
    path = Path(row["file_path"])
    if not path.exists():
        raise LookupError("导出文件已被移动或删除")
    mime = "application/zip" if path.suffix.lower() == ".zip" else "application/pdf"
    return send_file(str(path), mimetype=mime, as_attachment=True, download_name=row["file_name"] or path.name, conditional=True)


@bp.post("/exports/<int:export_id>/save-as")
@handle_errors
def save_export_as(export_id: int):
    """由桌面外壳把导出文件复制到用户选择的位置。"""
    row = db.q1("SELECT * FROM application_exports WHERE id=?", (export_id,))
    if not row:
        raise LookupError("导出记录不存在")
    dest = body().get("dest")
    if not dest:
        raise ValueError("必须提供目标路径")
    import shutil

    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(row["file_path"], dest)
    return ok({"path": dest})


def _unused() -> Any:
    return json, config, ApiError

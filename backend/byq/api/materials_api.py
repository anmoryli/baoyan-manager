"""材料库：导入、版本、范围、预览与本地转换。"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any

from flask import request, send_file

from .. import config, db
from ..services import convert, materials as svc
from ..services import text_extract
from .common import ApiError, body, handle_errors, make_blueprint, ok

bp = make_blueprint("materials", "/api")

MIMES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _save_upload(f) -> tuple[Path, str]:
    name = f.filename or "未命名"
    ext = Path(name).suffix.lower()
    if ext not in text_extract.SUPPORTED_EXTS:
        raise ApiError(f"不支持的文件类型：{ext or '未知'}。支持 PDF、DOCX、TXT、CSV、XLSX 和常见图片。", 400, "unsupported")
    config.ensure_dirs()
    tmp = config.TMP_DIR / "uploads" / f"{uuid.uuid4().hex}{ext}"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    f.save(str(tmp))
    return tmp, name


def _parse_scopes(raw: Any) -> list[dict]:
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raise ValueError("scopes 必须是 JSON 数组")
    if not isinstance(raw, list):
        raise ValueError("scopes 必须是数组")
    out = []
    for s in raw:
        if not isinstance(s, dict) or not s.get("school_id"):
            raise ValueError("每个范围必须包含 school_id")
        out.append(s)
    return out


@bp.get("/materials/categories")
@handle_errors
def categories():
    return ok({"categories": svc.CATEGORIES, "supported_exts": sorted(text_extract.SUPPORTED_EXTS)})


@bp.get("/materials")
@handle_errors
def list_materials():
    f = {
        "tab": request.args.get("tab", "general"),
        "q": request.args.get("q", ""),
        "category": request.args.get("category", ""),
        "school_id": request.args.get("school_id") or None,
        "college_id": request.args.get("college_id") or None,
        "program_id": request.args.get("program_id") or None,
        "application_id": request.args.get("application_id") or None,
    }
    items = svc.list_materials(f)
    return ok({"items": items, "total": len(items)})


@bp.post("/materials/import")
@handle_errors
def import_material():
    files = request.files.getlist("file")
    if not files:
        raise ValueError("请选择要导入的文件")
    name = request.form.get("name", "")
    category = request.form.get("category", "其他")
    scope_type = request.form.get("scope_type", "general")
    notes = request.form.get("notes", "")
    scopes = _parse_scopes(request.form.get("scopes"))
    sync = request.form.get("sync") == "1"
    created = []
    try:
        for f in files:
            tmp, original = _save_upload(f)
            try:
                m = svc.import_material(
                    tmp, original, name=name if len(files) == 1 else "", category=category, scope_type=scope_type, scopes=scopes, notes=notes, sync=sync
                )
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            created.append(m)
    except ValueError as e:
        raise ApiError(str(e), 400, "invalid")
    return ok({"materials": created})


@bp.get("/materials/<int:material_id>")
@handle_errors
def get_material(material_id: int):
    m = svc.get_material(material_id, with_text=False)
    if not m:
        raise LookupError("材料不存在")
    return ok({"material": m})


@bp.patch("/materials/<int:material_id>")
@handle_errors
def patch_material(material_id: int):
    data = body()
    if "scopes" in data:
        data["scopes"] = _parse_scopes(data["scopes"])
    return ok({"material": svc.update_material(material_id, data)})


@bp.delete("/materials/<int:material_id>")
@handle_errors
def remove_material(material_id: int):
    svc.delete_material(material_id)
    return ok()


@bp.post("/materials/<int:material_id>/versions")
@handle_errors
def add_version(material_id: int):
    f = request.files.get("file")
    if not f:
        raise ValueError("请选择新版本文件")
    tmp, original = _save_upload(f)
    try:
        m = svc.add_version(material_id, tmp, original, note=request.form.get("note", ""), sync=request.form.get("sync") == "1")
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return ok({"material": m})


@bp.get("/materials/<int:material_id>/file")
@handle_errors
def material_file(material_id: int):
    vid = request.args.get("version")
    if vid:
        v = db.q1("SELECT * FROM material_versions WHERE id=? AND material_id=?", (int(vid), material_id))
    else:
        v = db.q1("SELECT * FROM material_versions WHERE material_id=? ORDER BY version_no DESC LIMIT 1", (material_id,))
    if not v:
        raise LookupError("文件版本不存在")
    # converted=1：返回由原件转换得到的 PDF（供预览），原件始终保留
    if request.args.get("converted") == "1":
        conv = v.get("converted_path") or ""
        if not conv or not Path(conv).exists():
            raise LookupError("该版本还没有转换后的 PDF")
        return send_file(conv, mimetype="application/pdf", conditional=True, max_age=0)
    path = Path(v["file_path"])
    if not path.exists():
        raise LookupError("文件在磁盘上不存在")
    return send_file(str(path), mimetype=MIMES.get(v["ext"], "application/octet-stream"), conditional=True, max_age=0)


@bp.get("/materials/<int:material_id>/text")
@handle_errors
def material_text(material_id: int):
    vid = request.args.get("version")
    return ok(svc.material_text(material_id, int(vid) if vid else None, limit=int(request.args.get("limit") or 6000)))


@bp.post("/materials/<int:material_id>/versions/<int:version_id>/convert")
@handle_errors
def convert_version(material_id: int, version_id: int):
    """把原件转换为 PDF。桌面外壳完成 DOCX 转换后回传 pdf_path；否则由后端转换。"""
    v = db.q1("SELECT * FROM material_versions WHERE id=? AND material_id=?", (version_id, material_id))
    if not v:
        raise LookupError("文件版本不存在")
    data = body()
    src = Path(v["file_path"])
    dst = src.parent / "converted.pdf"
    method = data.get("method") or "auto"
    if data.get("pdf_path"):
        produced = Path(data["pdf_path"])
        if not produced.exists():
            raise ApiError("转换结果文件不存在", 400, "convert_failed")
        if produced.resolve() != dst.resolve():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(produced, dst)
        res = {"ok": True, "method": "desktop"}
    else:
        res = convert.convert_file(src, dst, method=method)
    if not res.get("ok"):
        raise ApiError(f"转换失败：{res.get('error', '未知错误')}", 400, "convert_failed")
    db.execute("UPDATE material_versions SET converted_path=?, converted_at=? WHERE id=?", (str(dst), db.now_iso(), version_id))
    return ok({"converted_path": str(dst), "method": res.get("method"), "page_count": text_extract.page_count(dst)})


def _unused() -> Any:
    return config

"""本机预览入口。学生确认前不改正式记录。"""
from flask import request

from .common import handle_errors, make_blueprint, ok
from ..services.growth_import import parse_file
from ..services.growth import owner
from ..services.transcript import parse_transcript

bp = make_blueprint("growth_import", "/api/import")


@bp.get("/operator")
@handle_errors
def operator():
    return ok(operator=owner())


@bp.post("/transcript")
@handle_errors
def transcript():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        raise ValueError("请选择成绩单")
    raw = upload.read(20 * 1024**2 + 1)
    if len(raw) > 20 * 1024**2:
        raise ValueError("单个文件上限为 20 MB")
    try:
        return ok(parse_transcript(upload.filename, raw, owner=owner()))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"成绩单读取失败，请检查文件格式（{type(exc).__name__}）") from exc


@bp.post("/preview")
@handle_errors
def preview():
    upload = request.files.get("file")
    if not upload:
        raise ValueError("请选择文件")
    raw = upload.read(20 * 1024**2 + 1)
    if len(raw) > 20 * 1024**2:
        raise ValueError("单个文件上限为 20 MB")
    try:
        sheets = parse_file(upload.filename, raw, request.form.get("text") == "1")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{upload.filename} 读取失败，请检查格式或重新导出（{type(exc).__name__}）") from exc
    return ok(sheets=sheets)

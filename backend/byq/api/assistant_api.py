"""统一智能体入口。对话和工具审批都只对当前账号开放。"""
import json
import logging
import tempfile
from pathlib import Path

from flask import request, send_file

from .common import body, handle_errors, make_blueprint, ok
from ..services import assistant_runtime as runtime, assistant_tools, growth
from ..services import assistant_bundle, assistant_workflow

bp = make_blueprint("assistant", "/api/assistant")


@bp.get("")
@handle_errors
def index():
    user = growth.owner()
    thread = request.args.get("thread")
    rows = runtime.history(user, thread)
    if thread:
        for row in rows:
            row["trace"] = json.loads(row["trace"])
    return ok(items=rows, roles={k: v[1] for k, v in assistant_tools.ROLES.items() if k != "成长助手"})


@bp.post("/preview")
@handle_errors
def preview():
    return ok(preview=runtime.prepare(growth.owner(), body()))


@bp.post("/runs")
@handle_errors
def start():
    owner = growth.owner()
    if request.mimetype != "multipart/form-data":
        return ok(runtime.start(owner, body()))
    data = json.loads(request.form.get("data","{}"))
    files = request.files.getlist("files")
    if not isinstance(data,dict) or not 1 <= len(files) <= 100:
        raise ValueError("每次请选择 1 到 100 个文件")
    uploads = AuthorizedFiles()
    try:
        uploads.save(files)
        return ok(runtime.start(owner,data,uploads=uploads))
    except Exception:
        uploads.cleanup()
        raise


class AuthorizedFiles:
    """每轮只读用户亲自选中的文件，目录和原件不进材料库。"""
    def __init__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="byq-authorized-")
        self.paths = []

    def save(self, files):
        remaining = 200*1024*1024
        for index, upload in enumerate(files):
            name = upload.filename or ""
            if (not name or any(c in name for c in "/\\:\x00") or Path(name).is_reserved()
                    or Path(name).suffix.lower() not in assistant_bundle.EXTENSIONS):
                raise ValueError("请核对文件名和格式，支持 PDF、图片、DOCX 和 TXT")
            path = Path(self.folder.name)/str(index)/name
            path.parent.mkdir()
            with path.open("xb") as target:
                while chunk := upload.stream.read(1024*1024):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError("本次文件合计超过 200 MB")
                    target.write(chunk)
            self.paths.append(path)

    def cleanup(self):
        try:
            self.folder.cleanup()
        except OSError:
            logging.exception("本次授权文件清理失败")


@bp.get("/runs/<key>/pdf")
@handle_errors
def pdf(key):
    owner = growth.owner()
    row = runtime.detail(owner,key)
    workflow = row.get("workflow") or {}
    path = assistant_workflow.output_path(owner,key)
    if row["status"]!="done" or not workflow.get("pdf") or not path.is_file():
        raise LookupError("没有可用的合并件")
    response = send_file(path,mimetype="application/pdf",as_attachment=request.args.get("download")=="1",
                         download_name="申请材料草稿.pdf" if workflow.get("draft") else "申请材料.pdf")
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/runs/<key>")
@handle_errors
def detail(key):
    return ok(runtime.detail(growth.owner(), key))


@bp.post("/runs/<key>")
@handle_errors
def control(key):
    runtime.control(growth.owner(), key, body())
    return ok()

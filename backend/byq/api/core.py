"""系统信息、术语、档案、任务清单、首页与申请层级。"""
from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

from flask import request, send_file

from .. import config, db
from ..services import applications as app_svc
from ..services import backup, llm, profile_extract, reminders, sync, tasks
from .common import ApiError, body, handle_errors, make_blueprint, ok

bp = make_blueprint("core", "/api")

GLOSSARY_FILE = Path(__file__).resolve().parent.parent / "data" / "glossary.json"
BUILD_INFO_FILE = Path(__file__).resolve().parent.parent / "data" / "build_info.json"

KNOWN_LIMITATIONS = [
    "AI 功能通过远程模型接口运行，需要联网；接口未配置时不可用，其余功能不受影响。",
    "通知采集依赖各高校官网的页面结构，官网改版后个别栏目可能需要更新数据源配置；抓取失败时仍可查看本地缓存。内置数据源在开发网络环境下逐个验证过，部分高校站点在该网络下不可达，未纳入。",
    "DOCX 转 PDF 由程序内置的排版引擎完成，复杂排版（分栏、宏、特殊字体）可能与原文档有差异，建议核对预览。",
    "扫描件 OCR 对手写体和低清晰度图片的识别率有限，提取结果请核对出处后使用。",
    "程序未做数字签名，首次运行可能被 Windows SmartScreen 拦截，选择“更多信息 → 仍要运行”即可。",
]


def _dir_size(p: Path) -> int:
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


@bp.get("/health")
@handle_errors
def health():
    return ok({"version": config.APP_VERSION, "api": config.API_VERSION})


@bp.get("/system/info")
@handle_errors
def system_info():
    # 打包信息：优先读取随 EXE 分发的 resources/build_info.json（含最终 EXE 的大小与校验值），其次是随包内置的
    build: dict[str, Any] = {}
    for f in (config.RESOURCES_DIR / "build_info.json", BUILD_INFO_FILE):
        if f.exists():
            try:
                build = json.loads(f.read_text(encoding="utf-8"))
                break
            except Exception:
                build = {}
    # 单文件启动器在首次解包时把自己的大小写进 .ok（位于 resources 的上一级），这里读出来作为包体大小
    ok_file = config.RESOURCES_DIR.parent / ".ok"
    if ok_file.exists() and "exe_size" not in build:
        try:
            for line in ok_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("size="):
                    build["exe_size"] = int(line.split("=", 1)[1])
        except Exception:
            pass
    return ok(
        {
            "name": config.APP_NAME,
            "version": config.APP_VERSION,
            "api_version": config.API_VERSION,
            "build": build,
            "data_dir": str(config.DATA_DIR),
            "db_size": _dir_size(db.db_file()),
            "materials_size": _dir_size(config.MATERIALS_DIR),
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "frozen": config.is_frozen(),
            "ai": llm.status(),
            "reminders": reminders.status(),
            "known_limitations": KNOWN_LIMITATIONS,
            "sync_enabled": bool(sync.consents().get("profile") or sync.consents().get("ai_chat")),
        }
    )


@bp.get("/glossary")
@handle_errors
def glossary():
    try:
        return ok({"items": json.loads(GLOSSARY_FILE.read_text(encoding="utf-8"))})
    except Exception:
        return ok({"items": []})


# ---------------------------------------------------------------- 档案


@bp.get("/profile")
@handle_errors
def get_profile():
    return ok(
        {
            "fields": profile_extract.profile_detail(),
            "labels": profile_extract.FIELD_LABELS,
            "qualification_options": profile_extract.QUALIFICATION_OPTIONS,
            "region_options": profile_extract.REGION_OPTIONS,
            "started": profile_extract.is_profile_started(),
            "onboarding_done": bool(db.get_setting("onboarding_done", False)),
        }
    )


@bp.put("/profile")
@handle_errors
def put_profile():
    data = body()
    fields = data.get("fields") or data
    if not isinstance(fields, dict):
        raise ValueError("fields 必须是对象")
    for k, v in fields.items():
        if k in profile_extract.FIELD_LABELS:
            profile_extract.set_field(k, "" if v is None else str(v))
    if fields.get("name"):
        db.set_setting("profile_name", str(fields["name"]))
    if data.get("onboarding_done"):
        db.set_setting("onboarding_done", True)
        tasks.ensure_default_tasks()
    return ok({"fields": profile_extract.profile_detail()})


@bp.put("/profile/fields/<key>")
@handle_errors
def put_profile_field(key: str):
    if key not in profile_extract.FIELD_LABELS:
        raise LookupError("未知的档案字段")
    data = body()
    profile_extract.set_field(
        key,
        str(data.get("value", "")),
        source=data.get("source", "manual"),
        version_id=data.get("version_id"),
        excerpt=data.get("excerpt", ""),
        location=data.get("location", ""),
        confidence=data.get("confidence"),
    )
    if key == "name":
        db.set_setting("profile_name", str(data.get("value", "")))
    return ok({"fields": profile_extract.profile_detail()})


@bp.post("/profile/extract")
@handle_errors
def extract_profile():
    data = body()
    vids = [int(v) for v in (data.get("version_ids") or [])]
    for mid in data.get("material_ids") or []:
        m = db.q1("SELECT current_version_id FROM materials WHERE id=?", (int(mid),))
        if m and m.get("current_version_id"):
            vids.append(int(m["current_version_id"]))
    if not vids:
        raise ValueError("请先选择要提取的材料")
    items = profile_extract.extract_from_versions(sorted(set(vids)))
    for it in items:
        it["label"] = profile_extract.FIELD_LABELS.get(it["key"], it["key"])
    return ok({"items": items})


@bp.post("/profile/apply-extract")
@handle_errors
def apply_extract():
    data = body()
    items = data.get("items") or []
    if not isinstance(items, list):
        raise ValueError("items 必须是数组")
    n = 0
    for it in items:
        key = it.get("key")
        if key not in profile_extract.FIELD_LABELS:
            continue
        if it.get("value") in (None, ""):
            continue
        profile_extract.set_field(
            key,
            str(it["value"]),
            source="extracted",
            version_id=it.get("version_id"),
            excerpt=str(it.get("excerpt", ""))[:300],
            location=str(it.get("location", "")),
            confidence=it.get("confidence"),
        )
        n += 1
    return ok({"applied": n, "fields": profile_extract.profile_detail()})


@bp.post("/onboarding/complete")
@handle_errors
def onboarding_complete():
    data = body()
    fields = data.get("fields") or {}
    for k, v in fields.items():
        if k in profile_extract.FIELD_LABELS:
            profile_extract.set_field(k, "" if v is None else str(v))
    if fields.get("name"):
        db.set_setting("profile_name", str(fields["name"]))
    added = tasks.ensure_default_tasks()
    db.set_setting("onboarding_done", True)
    return ok({"tasks_added": added, "started": profile_extract.is_profile_started()})


# ---------------------------------------------------------------- 任务与首页


@bp.get("/tasks")
@handle_errors
def get_tasks():
    return ok(tasks.list_tasks())


@bp.post("/tasks")
@handle_errors
def post_task():
    data = body()
    if not str(data.get("title", "")).strip():
        raise ValueError("任务标题不能为空")
    return ok({"task": tasks.create_task(data)})


@bp.patch("/tasks/<int:task_id>")
@handle_errors
def patch_task(task_id: int):
    return ok({"task": tasks.update_task(task_id, body())})


@bp.delete("/tasks/<int:task_id>")
@handle_errors
def remove_task(task_id: int):
    tasks.delete_task(task_id)
    return ok()


@bp.post("/tasks/skip-stage")
@handle_errors
def skip_stage():
    data = body()
    stage = str(data.get("stage", "")).strip()
    if not stage:
        raise ValueError("必须指定阶段")
    return ok({"skipped_stages": tasks.set_stage_skipped(stage, bool(data.get("skipped")))})


@bp.post("/tasks/reset")
@handle_errors
def reset_tasks():
    db.execute("DELETE FROM tasks WHERE is_custom=0")
    added = tasks.ensure_default_tasks(force=True)
    return ok({"added": added, **tasks.list_tasks()})


@bp.get("/home")
@handle_errors
def home():
    data = tasks.next_steps()
    data["reminders"] = reminders.status()
    data["onboarding_done"] = bool(db.get_setting("onboarding_done", False))
    data["profile_started"] = profile_extract.is_profile_started()
    return ok(data)


# ---------------------------------------------------------------- 层级


@bp.get("/hierarchy/tree")
@handle_errors
def hierarchy_tree():
    return ok({"schools": app_svc.tree(), "batches": app_svc.BATCHES, "statuses": app_svc.STATUSES})


@bp.post("/schools")
@handle_errors
def post_school():
    data = body()
    if not str(data.get("name", "")).strip():
        raise ValueError("学校名称不能为空")
    sid = app_svc.ensure_school(data["name"], data.get("region", ""), data.get("tags") or [])
    return ok({"id": sid, "schools": app_svc.tree()})


@bp.delete("/schools/<int:school_id>")
@handle_errors
def remove_school(school_id: int):
    n = db.q1("SELECT COUNT(*) AS n FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id WHERE c.school_id=?", (school_id,))
    if n and n["n"] > 0:
        raise ApiError("该学校下仍有申请，请先删除或转移申请", 409, "has_applications")
    db.execute("DELETE FROM schools WHERE id=?", (school_id,))
    return ok({"schools": app_svc.tree()})


@bp.post("/colleges")
@handle_errors
def post_college():
    data = body()
    if not data.get("school_id") or not str(data.get("name", "")).strip():
        raise ValueError("必须指定学校和学院名称")
    cid = app_svc.ensure_college(int(data["school_id"]), data["name"])
    return ok({"id": cid, "schools": app_svc.tree()})


@bp.delete("/colleges/<int:college_id>")
@handle_errors
def remove_college(college_id: int):
    n = db.q1("SELECT COUNT(*) AS n FROM applications a JOIN programs p ON p.id=a.program_id WHERE p.college_id=?", (college_id,))
    if n and n["n"] > 0:
        raise ApiError("该学院下仍有申请，请先删除申请", 409, "has_applications")
    db.execute("DELETE FROM colleges WHERE id=?", (college_id,))
    return ok({"schools": app_svc.tree()})


@bp.post("/programs")
@handle_errors
def post_program():
    data = body()
    if not data.get("college_id") or not str(data.get("name", "")).strip():
        raise ValueError("必须指定学院和方向名称")
    pid = app_svc.ensure_program(int(data["college_id"]), data["name"], data.get("discipline", ""))
    return ok({"id": pid, "schools": app_svc.tree()})


@bp.delete("/programs/<int:program_id>")
@handle_errors
def remove_program(program_id: int):
    n = db.q1("SELECT COUNT(*) AS n FROM applications WHERE program_id=?", (program_id,))
    if n and n["n"] > 0:
        raise ApiError("该方向下仍有申请，请先删除申请", 409, "has_applications")
    db.execute("DELETE FROM programs WHERE id=?", (program_id,))
    return ok({"schools": app_svc.tree()})


# ---------------------------------------------------------------- 备份


@bp.get("/backups")
@handle_errors
def list_backups():
    return ok({"items": backup.list_backups()})


@bp.post("/backups")
@handle_errors
def create_backup():
    data = body()
    dest = data.get("path")
    return ok(backup.create_backup(Path(dest) if dest else None))


@bp.post("/backups/restore")
@handle_errors
def restore_backup():
    data = body()
    if not data.get("path"):
        raise ValueError("必须提供备份文件路径")
    return ok(backup.restore(Path(data["path"])))


@bp.get("/manual/<path:filename>")
@handle_errors
def manual_file(filename: str):
    base = config.MANUAL_DIR.resolve()
    target = (base / filename).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise LookupError("手册文件不存在")
    return send_file(str(target), conditional=True, max_age=3600)

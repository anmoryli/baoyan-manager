"""Flask 应用工厂。"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from . import config, db
from .api import growth_api, import_api, projects_api, study_api, assistant_api, mcp_api, memory_api, models_api
from .services import assistant_runtime, memory
from .api import ai_api, applications_api, core, materials_api, notices_api, privacy_api, schedule_api
from .services import backup, desktop_notices, devices, notices, reminders, sync


def _background_maintenance(app: Flask) -> None:
    """定时增量更新通知；启动时按需补抓一次。"""

    def loop() -> None:
        time.sleep(25)
        while True:
            if not devices.allowed():
                time.sleep(15)
                continue
            try:
                interval = float(db.get_setting("refresh_interval_hours", 1 / 12) or 1 / 12)
                last = db.get_setting("notices_last_refresh", "") or ""
                stale = True
                if last:
                    try:
                        stale = (time.time() - time.mktime(time.strptime(last[:19], "%Y-%m-%dT%H:%M:%S"))) > interval * 3600
                    except Exception:
                        stale = True
                job = db.get_setting("refresh_job", {}) or {}
                if stale and job.get("status") != "running" and db.get_setting("auto_refresh", True):
                    db.set_setting("refresh_job", {"status": "running", "started_at": db.now_iso(), "auto": True})
                    try:
                        result = notices.refresh_desktop(only_enabled=True)
                        result["status"] = "done"
                    except Exception as e:  # noqa: BLE001
                        result = {"status": "error", "error": f"{type(e).__name__}: {e}", "finished_at": db.now_iso()}
                    db.set_setting("refresh_job", result)
            except Exception:
                app.logger.exception("自动刷新通知失败")
            time.sleep(60)

    threading.Thread(target=loop, name="byq-maintenance", daemon=True).start()


def create_app(start_services: bool = True, auto_backup: bool = True) -> Flask:
    config.ensure_dirs()
    db.init_db()
    memory.init_db()
    assistant_runtime.init_db()
    try:
        notices.load_builtin_sources()
    except Exception:
        pass

    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024 * 1024
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False
    for module in (growth_api, import_api, projects_api, study_api, assistant_api, mcp_api, memory_api, models_api):
        app.register_blueprint(module.bp)

    for bp in (core.bp, notices_api.bp, materials_api.bp, applications_api.bp, schedule_api.bp, ai_api.bp, privacy_api.bp):
        app.register_blueprint(bp)

    # 桌面外壳需要探活，登录和设备管理在锁定时也能使用。
    app.extensions["device_check"] = devices.allowed
    public = {"/api/health", "/api/privacy/activate", "/api/privacy/email/login", "/api/privacy/email/send",
              "/api/devices/status", "/api/devices/bind", "/api/devices/unbind"}

    @app.before_request
    def require_device():
        if not request.path.startswith("/api/"):
            return None
        if request.path in public:
            if request.path.startswith("/api/privacy/") and not app.testing:
                data = request.get_json(silent=True)
                if not isinstance(data, dict) or data.get("server_url", sync.PUBLIC_SERVER) != sync.PUBLIC_SERVER:
                    return jsonify(ok=False, error="请使用指定的登录服务器"), 400
            return None
        if not app.extensions["device_check"]():
            return jsonify(ok=False, code="device_required", error="请先登录并通过设备验证"), 403
        return None

    static_dir = Path(config.STATIC_DIR)

    @app.get("/")
    @app.get("/<path:path>")
    def spa(path: str = ""):
        if path.startswith("api/"):
            return jsonify({"ok": False, "error": "接口不存在"}), 404
        if path:
            target = static_dir / path
            if target.is_file():
                return send_from_directory(str(static_dir), path, max_age=3600)
        index = static_dir / "index.html"
        if index.is_file():
            return send_from_directory(str(static_dir), "index.html", max_age=0)
        return jsonify({"ok": True, "message": "保研全流程管理后端已启动，前端资源尚未构建。", "version": config.APP_VERSION})

    if start_services:
        # 上次退出时被打断的任务已不存在，允许本次启动继续刷新。
        if (db.get_setting("refresh_job", {}) or {}).get("status") == "running":
            db.set_setting("refresh_job", {"status": "error", "error": "上次刷新被中断，等待重新抓取"})
            db.set_setting("notices_last_refresh", "")
        reminders.start_service()
        _background_maintenance(app)
        desktop_notices.start()
        if auto_backup and db.get_setting("auto_backup", True):
            def after_login():
                while not devices.allowed():
                    time.sleep(5)
                backup.auto_backup()
            threading.Thread(target=after_login, name="byq-backup", daemon=True).start()
    return app

"""保研全流程管理 · 运营后台 (operations backend).

One Flask app serves two surfaces:

* ``/api/v1/...``  – the authenticated JSON API the desktop client syncs to
* ``/admin/...``   – the server-rendered Chinese admin UI
* ``/healthz``     – container health check

The app never logs request bodies.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Mapping

from flask import Flask, jsonify, render_template, request
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .ai import bp as ai_bp
from .admin import bp as admin_bp
from .admin.bootstrap import ensure_admin_user
from .api import bp as api_bp
from .api.errors import ApiError
from .api.ratelimit import RateLimiter
from .config import API_VERSION, Settings

__all__ = ["create_app"]

_API_ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    429: "rate_limited",
    500: "internal_error",
}

_HTTP_MESSAGES = {
    400: "请求无效。",
    401: "未登录或登录已过期。",
    403: "没有权限。",
    404: "页面不存在。",
    405: "请求方法不被允许。",
    413: "请求体过大。",
    429: "请求过于频繁，请稍后再试。",
    500: "服务器内部错误。",
}


class _RequestAwareSessionInterface(SecureCookieSessionInterface):
    """Mark the session cookie ``Secure`` exactly when the request used HTTPS."""

    def get_cookie_secure(self, app: Flask) -> bool:  # noqa: ARG002 - Flask API
        return request.is_secure


def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def _api_error(exc: ApiError):
        response = jsonify(exc.to_dict())
        response.status_code = exc.status
        if exc.status == 401:
            response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        code = exc.code or 500
        if _is_api_request():
            return jsonify({"error": _API_ERROR_CODES.get(code, "http_error")}), code
        default_description = type(exc).description
        message = exc.description if exc.description != default_description else _HTTP_MESSAGES.get(code, "请求失败。")
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(500)
    def _internal_error(_exc: Exception):
        if _is_api_request():
            return jsonify({"error": "internal_error"}), 500
        return render_template("error.html", code=500, message=_HTTP_MESSAGES[500]), 500


def _register_hooks(app: Flask) -> None:
    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.path.startswith("/admin"):
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "same-origin"
            response.headers["X-Robots-Tag"] = "noindex"
        return response


def create_app(env: Mapping[str, str] | None = None, config: Mapping | None = None) -> Flask:
    """Build the application.

    ``env`` overrides ``os.environ`` (used by the tests); ``config`` is merged
    into ``app.config`` afterwards.
    """
    settings = Settings.from_env(env)

    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=settings.secret_key,
        MAX_CONTENT_LENGTH=settings.max_body_bytes,
        SESSION_COOKIE_NAME="byq_ops_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,  # decided per request, see _RequestAwareSessionInterface
        PERMANENT_SESSION_LIFETIME=settings.session_lifetime,
        OPS_API_VERSION=API_VERSION,
        OPS_INSTANCE_DIR=str(settings.instance_dir),
        OPS_DB_PATH=str(settings.db_path),
        OPS_ENROLL_KEY=settings.enroll_key,
        OPS_ADMIN_USER=settings.admin_user,
        OPS_ADMIN_PASSWORD=settings.admin_password,
        OPS_TRUST_PROXY=settings.trust_proxy,
        OPS_ENROLL_RATE_LIMIT=settings.enroll_rate_limit,
        OPS_LOGIN_RATE_LIMIT=settings.login_rate_limit,
        OPS_RATE_LIMIT_WINDOW=settings.rate_limit_window,
    )
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    app.json.mimetype = "application/json; charset=utf-8"
    if config:
        app.config.update(config)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    if app.config["OPS_TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.session_interface = _RequestAwareSessionInterface()

    window = app.config["OPS_RATE_LIMIT_WINDOW"]
    app.extensions["enroll_limiter"] = RateLimiter(app.config["OPS_ENROLL_RATE_LIMIT"], window)
    app.extensions["login_limiter"] = RateLimiter(app.config["OPS_LOGIN_RATE_LIMIT"], window)

    db.init_app(app)
    ensure_admin_user(app)

    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(ai_bp)
    _register_error_handlers(app)
    _register_hooks(app)

    @app.get("/healthz")
    def healthz():
        try:
            db.get_db().execute("SELECT 1").fetchone()
        except sqlite3.Error:
            app.logger.exception("healthz: 数据库不可用")
            return jsonify({"ok": False}), 503
        return jsonify({"ok": True})

    if not app.config["OPS_ENROLL_KEY"]:
        app.logger.warning("BYQ_OPS_ENROLL_KEY 未设置：/api/v1/enroll 将返回 503，客户端无法注册。")

    return app

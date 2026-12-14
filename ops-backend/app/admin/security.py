"""Session, CSRF and login helpers for the admin UI."""

from __future__ import annotations

import hmac
import secrets
from functools import wraps
from typing import Callable
from urllib.parse import urlsplit

from flask import redirect, request, session, url_for
from werkzeug.exceptions import BadRequest

CSRF_SESSION_KEY = "csrf_token"
ADMIN_SESSION_KEY = "admin_user"


def get_csrf_token() -> str:
    """Session-bound CSRF token, created on first use."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def verify_csrf() -> None:
    expected = session.get(CSRF_SESSION_KEY) or ""
    provided = request.form.get("csrf_token") or ""
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        raise BadRequest(description="CSRF 校验失败，请刷新页面后重试。")


def is_safe_next_url(target: str | None) -> bool:
    """Only same-site, path-only targets are accepted after login."""
    if not target:
        return False
    parts = urlsplit(target)
    return (
        not parts.scheme
        and not parts.netloc
        and parts.path.startswith("/")
        and not parts.path.startswith("//")
        and not parts.path.startswith("/\\")
    )


def current_target() -> str:
    """Current path (with query string) for the ``next`` parameter."""
    query = request.query_string.decode("utf-8", "replace")
    return request.path + (f"?{query}" if query else "")


def login_required(view: Callable) -> Callable:
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get(ADMIN_SESSION_KEY):
            return redirect(url_for("admin.login", next=current_target()))
        return view(*args, **kwargs)

    return wrapped

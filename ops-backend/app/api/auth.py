"""Bearer-token authentication for the sync API.

Only ``sha256(token)`` is stored, so a database copy can never be replayed
against the API.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3

from flask import request

from ..db import get_db
from .errors import ApiError

TOKEN_RE = re.compile(r"^[0-9a-f]{64}$")


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def require_user() -> sqlite3.Row:
    """Return the ``users`` row for the bearer token or raise 401."""
    header = request.headers.get("Authorization", "")
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError("unauthorized", 401)
    raw_token = parts[1].strip()
    if not TOKEN_RE.fullmatch(raw_token):
        raise ApiError("unauthorized", 401)
    row = get_db().execute(
        "SELECT * FROM users WHERE token_hash = ?", (hash_token(raw_token),)
    ).fetchone()
    if row is None:
        raise ApiError("unauthorized", 401)
    return row

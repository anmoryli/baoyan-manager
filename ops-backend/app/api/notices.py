"""只读的公开通知分页接口，独立于学生档案库。"""
from contextlib import closing
from pathlib import Path
import json
import sqlite3

from flask import current_app, jsonify, request

from .errors import ApiError


def notice_feed():
    try:
        after = int(request.args.get("after", "0"))
        limit = int(request.args.get("limit", "50"))
        if not (0 <= after < 2**63 and 1 <= limit <= 100):
            raise ValueError
    except ValueError:
        raise ApiError("after 或 limit 超出范围")
    path = Path(current_app.config["OPS_DB_PATH"]).resolve().parent / "collector" / "feed.db"
    if not path.is_file():
        raise ApiError("采集服务尚未发布数据", 503)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        generation, updated = conn.execute("SELECT generation,updated FROM publication").fetchone()
        if request.args.get("generation", generation) != generation:
            after = 0
        rows = conn.execute("SELECT seq, payload FROM feed WHERE seq>? ORDER BY seq LIMIT ?",
                            (after, limit + 1)).fetchall()
    page = rows[:limit]
    return jsonify(items=[json.loads(row[1]) for row in page], generation=generation,
                   updated_at=updated, after=page[-1][0] if page else after, more=len(rows) > limit)

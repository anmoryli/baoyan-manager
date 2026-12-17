"""学生端只下载公开公告，按服务器分别保存同步进度。"""
from collections import Counter
from urllib.parse import urlsplit

import requests

from .. import db
from . import notices


def pull(server: str) -> dict:
    address = urlsplit(server)
    if (not address.hostname or address.username is not None or address.query or address.fragment
            or not (address.scheme == "https" or
                    address.scheme == "http" and address.hostname in ("localhost", "127.0.0.1", "::1"))):
        raise ValueError("通知服务器请填写 HTTPS 地址")
    key = "notice_cursor:" + server
    cursor = db.get_setting(key, {"after": 0})
    counts = Counter()
    while True:
        response = requests.get(server + "/api/v1/notices", params=cursor,
                                timeout=(5, 30), allow_redirects=False)
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("请直接配置通知服务器的最终地址")
        page = response.json()
        # 换库时可以从头开始，同一个库必须一直往后翻。
        same = page["generation"] == cursor.get("generation")
        if page["more"] and page["after"] <= (cursor["after"] if same else 0):
            raise ValueError("通知服务器返回了重复页")
        for item in page["items"]:
            link = urlsplit(item["url"])
            if link.scheme not in ("https", "http") or not link.hostname:
                raise ValueError("公告原文地址无效")
            source = notices.get_source(item["source_id"]) or {
                "id": item["source_id"],
                "kind": "aggregator" if item["kind"] == "aggregated" else "grad_school",
            }
            _, action = notices.upsert_notice(source, item, None, remote=True)
            counts[action] += 1
        # 每页全部写完才记进度。中途退出后重放本页，按原文地址去重。
        cursor = {"generation": page["generation"], "after": page["after"]}
        db.set_setting(key, cursor)
        if not page["more"]:
            break
    finished = db.now_iso()
    db.set_setting("notices_last_refresh", finished)
    result = dict(source_id="server", new=counts["new"], updated=counts["updated"])
    return dict(sources=1, new=counts["new"], updated=counts["updated"],
                failed_sources=[], results=[result], finished_at=finished)

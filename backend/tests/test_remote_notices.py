"""模拟服务器分页和断线，使用真实的本机通知库。"""
import pytest
import requests

from byq import db
from byq.services import notices


def test_feed_resume(clean_db, monkeypatch):
    monkeypatch.setenv("BYQ_NOTICE_SERVER", "https://notice.example")
    item = dict(source_id="chsi_national", kind="national", title="大学推免公告",
                url="https://example.org/a", school="大学", apply_end="2026-08-01")
    calls = []

    def download(url, params, **kwargs):
        calls.append(params["after"])
        if len(calls) == 2:
            raise requests.Timeout()
        reply = requests.Response()
        reply.status_code = 200
        first = not params["after"]
        row = item if first else dict(item, apply_end="2026-09-01")
        reply._content = db.jdumps(dict(items=[row], after=1 if first else 2,
                                        generation="a", more=first)).encode()
        return reply

    monkeypatch.setattr(requests, "get", download)
    with pytest.raises(requests.Timeout):
        notices.refresh_desktop()
    db.execute("UPDATE notices SET favorite=1,raw_text='已下载正文'")
    assert notices.refresh_desktop()["updated"] == 1
    assert calls == [0, 1, 1]
    assert db.q("SELECT favorite,raw_text,apply_end,change_flag FROM notices") == [
        dict(favorite=1, raw_text="已下载正文", apply_end="2026-09-01", change_flag="改期")]
    assert notices.refresh_desktop()["updated"] == 0

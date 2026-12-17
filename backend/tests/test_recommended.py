"""推免专栏翻页、原文选择和失败续抓。"""
import pytest
from bs4 import BeautifulSoup
from byq.services import recommended as source


def _page(offset):
    return BeautifulSoup(f"""
        <li><div class="title"><a href="/copy"><a href="https://example.edu.cn/{offset}">
        北京大学2027年接收推荐免试研究生通知</a></a></div><div class="time">2026-09-01</div></li>
        <div class="page"><a href="?start={offset+80}">下一页</a><a href="?start=160">末页</a></div>
    """, "html.parser")


def test_resume(monkeypatch):
    state = {}
    monkeypatch.setattr(source.db, "get_setting", state.get)
    monkeypatch.setattr(source.db, "set_setting", state.__setitem__)
    monkeypatch.setattr(source.time, "sleep", lambda _: None)
    monkeypatch.setattr(source, "_page", lambda url: _page(int(url.split("=")[1]) if "=" in url else 0))
    crawl = source.collect()
    first = next(crawl)
    assert first["school"] == "北京大学" and first["region"] == "北京"
    assert first["date"] == "2026-09-01" and first["url"] == "https://example.edu.cn/0"
    assert next(crawl)["url"].endswith("/80")
    crawl.close()
    assert not state
    for expected in (80, 160, 80):
        first, history = source.collect()
        assert first["url"].endswith("/0")
        assert history["url"].endswith(f"/{expected}")


def test_failed_history(monkeypatch):
    state = {source.CURSOR: 160}
    monkeypatch.setattr(source.db, "get_setting", state.get)
    monkeypatch.setattr(source.db, "set_setting", state.__setitem__)
    monkeypatch.setattr(source.time, "sleep", lambda _: None)
    monkeypatch.setattr(source, "_page", lambda url: _page(0) if url == source.ROOT else BeautifulSoup("", "html.parser"))
    with pytest.raises(ValueError, match="未返回"):
        list(source.collect())
    assert state[source.CURSOR] == 160

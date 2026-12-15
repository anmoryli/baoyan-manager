"""用仿真的高校列表验证翻页、断点和正文补抓。"""
import pytest

from byq import db
from byq.services import notices, scraper


def test_reverse_pages_and_resume(monkeypatch):
    home = "https://demo.edu.cn/list.htm"
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        page = {home: 3, "https://demo.edu.cn/list/2.htm": 2, "https://demo.edu.cn/list/1.htm": 1}[url]
        html = f'<li><a href="/news/{page}">推免通知{page}</a></li>'
        if page > 1:
            html += f'<a href="/list/{page-1}.htm">下 页</a>'
        return {"text": html}

    monkeypatch.setattr(scraper, "fetch", fetch)
    source = dict(list_url=home, config=dict(item_selector="li", max_pages=2))
    first = scraper.fetch_list(source)
    second = scraper.fetch_list(dict(source, cursor=first["cursor"]))
    assert [it["title"] for it in second["items"]] == ["推免通知3", "推免通知1"]
    assert calls.count(home) == 2 and not second["cursor"]


def test_partial_and_empty(monkeypatch):
    def fetch(url, **kwargs):
        if url.endswith("/2"):
            raise scraper.FetchError("超时")
        return {"text": '<li><a href="/n">通知</a></li><a href="/2">下一页</a>'}

    source = dict(list_url="https://demo.edu.cn/", config=dict(item_selector="li", max_pages=3))
    monkeypatch.setattr(scraper, "fetch", fetch)
    result = scraper.fetch_list(source)
    assert len(result["items"]) == 1 and "超时" in result["error"]
    source["config"]["item_selector"] = ".missing"
    with pytest.raises(scraper.FetchError):
        scraper.fetch_list(source)


def test_retry_details(app, monkeypatch):
    source = notices.get_source("pku_cs")
    url = "https://cs.pku.edu.cn/test-detail"
    item = dict(url=url, title="计算机学院接收推免生")
    monkeypatch.setattr(scraper, "fetch_list", lambda s: dict(items=[item]))
    assert notices.refresh_source(source, max_details=0)["new"] == 1
    monkeypatch.setattr(scraper, "fetch_detail", lambda *args: dict(text="本次推免申请截止到9月20日", links=[]))
    assert notices.refresh_source(source)["updated"] == 1
    assert "9月20日" in db.q1("SELECT raw_text FROM notices WHERE url=?", (url,))["raw_text"]


def test_relevance():
    assert not notices.is_baoyan_relevant("统考拟录取公示", "不含推免生")
    assert not notices.is_baoyan_relevant("博士研究生拟录取名单")
    assert notices.is_baoyan_relevant("接收推免生及直博生公告")


def test_json_history_stops_at_total(monkeypatch):
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return {"json": {"data": {"total": 3, "records": [{"title": "推免", "url": url}]}}}

    monkeypatch.setattr(scraper, "fetch", fetch)
    cfg = dict(json_items_path="data.records", page_size=1, max_pages=2,
               page_url_template="https://example.org/?p={page}")
    source = dict(list_url="https://example.org/?p=1", config=cfg)
    first = scraper.fetch_list(source)
    last = scraper.fetch_list(dict(source, cursor=first["cursor"]))
    assert [url[-1] for url in calls] == ["1", "2", "1", "3"]
    assert not last["cursor"]

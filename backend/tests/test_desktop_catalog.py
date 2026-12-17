"""全国目录的断点、历史页和单校失败恢复。"""
import pytest
from bs4 import BeautifulSoup

from byq import db
from byq.services import desktop_catalog as catalog


@pytest.fixture
def pages(monkeypatch, clean_db):
    catalog.summary()
    db.execute("DELETE FROM desktop_checks")
    db.set_setting(catalog.KEY, {})
    url = catalog.national.ROOT + "listZszc--schId-1,start-0.dhtml"
    monkeypatch.setattr(catalog.national, "_directory", lambda offset: ([("北京大学", url)], 0))
    def read(link):
        html = """<table class="ch-table"><tr><td><a href="/sch/viewZszc--1">推免报名通知</a></td>
                  <td>Mon Sep 25 08:56:29 CST 2023</td></tr></table>
                  <ul class="ch-page"><a href="/sch/listZszc--schId-1,start-20.dhtml">后页</a></ul>"""
        return BeautifulSoup(html, "html.parser")
    monkeypatch.setattr(catalog.national, "_page", read)
    return read


def test_resume(pages):
    assert list(catalog.step()) == []
    gen = catalog.step()
    assert next(gen)["date"] == "2023-09-25"
    gen.close()
    assert catalog.summary()["checked"] == 0
    assert list(catalog.step())[0]["region"] == "北京"
    assert db.get_setting(catalog.KEY)["queue"][0][1].endswith("start-20.dhtml")
    list(catalog.step())
    assert catalog.summary()["cycles"] == 1
    list(catalog.step())
    assert db.get_setting(catalog.KEY)["queue"][0][1].endswith("start-0.dhtml")


def test_retry(pages, monkeypatch):
    list(catalog.step())
    monkeypatch.setattr(catalog.national, "_page", lambda url: BeautifulSoup("", "html.parser"))
    list(catalog.step())
    assert catalog.summary()["failed"] == 1
    monkeypatch.setattr(catalog.national, "_page", pages)
    db.execute("UPDATE desktop_checks SET retry_at=0")
    assert list(catalog.step())[0]["school"] == "北京大学"
    assert catalog.summary()["failed"] == 0


def test_old_tail_page_disappears(pages, monkeypatch):
    def missing(offset):
        raise ValueError("末页已经移除")
    monkeypatch.setattr(catalog.national, "_directory", missing)
    db.set_setting(catalog.KEY, {"offset": 940, "failures": 2})
    with pytest.raises(ValueError):
        list(catalog.step())
    assert db.get_setting(catalog.KEY)["offset"] == 0

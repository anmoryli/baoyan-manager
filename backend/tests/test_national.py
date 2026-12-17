import json
import sqlite3
from contextlib import closing

from bs4 import BeautifulSoup

from byq import collector, db, config
from byq.services import national


def test_rotation_and_publication(clean_db, tmp_path, monkeypatch):
    root = tmp_path / "collector"
    root.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", root)
    collector.prepare()
    pages = {
        national.ROOT: """<div class="sch-item"><a class="js-yxk-yxmc">北京大学</a>
              <a href="/sch/listZszc--1">招生简章</a></div>
              <div class="ch-page"><a href="?start=920">末页</a><a href="?start=20">下一页</a></div>""",
        national.ROOT + "listZszc--1": """<table class="ch-table">
              <a href="/sch/viewZszc--1">2027年推免报名通知</a>
              <a href="/sch/viewZszc--2">统考报名</a></table>""",
        national.ROOT + "?start=20": """<div class="sch-item"><a class="js-yxk-yxmc">清华大学</a>
              <a href="/sch/listZszc--2">招生简章</a></div>""",
        national.ROOT + "listZszc--2": "<h2>服务异常</h2>",
    }
    monkeypatch.setattr(national, "_page", lambda url: BeautifulSoup(pages[url], "html.parser"))
    collector.scan_national()
    assert db.get_setting("national_offset") == 20
    collector.scan_national()
    assert db.get_setting("national_offset") == 0
    for _ in range(2):
        collector.publish(root, national.catalog())
    report = json.loads((root / "coverage.json").read_text(encoding="utf8"))
    assert any(s["school"] == "北京大学" and s["national"] == 1 for s in report["schools"])
    assert any(s["school"] == "清华大学" and s["last_status"] == "error" for s in report["sources"])
    with closing(sqlite3.connect(root / "feed.db")) as conn:
        assert conn.execute("SELECT seq FROM feed").fetchall() == [(1,)]
        db.execute("UPDATE notices SET relevant=0")
        collector.publish(root, national.catalog())
        assert conn.execute("SELECT COUNT(*) FROM feed").fetchone()[0] == 0

"""研招网每轮检查一页招生单位，整页入库后再记下一页。"""
import json
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .. import config, db
from .notices import is_baoyan_relevant

ROOT = "https://yz.chsi.com.cn/sch/"


def _page(url):
    # 只请求研招网目录里的本域链接，跳转到登录页也按失败记录。
    response = requests.get(url, timeout=(5, 12), allow_redirects=False)
    response.raise_for_status()
    return BeautifulSoup(response.content.decode("utf-8"), "html.parser")


def _directory(offset):
    page = _page(ROOT + (f"?start={offset}" if offset else ""))
    entries = []
    for card in page.select(".sch-item"):
        name = card.select_one("a.js-yxk-yxmc")
        link = card.select_one('a[href^="/sch/listZszc--"]')
        if name and link:
            entries.append((name.get_text(strip=True), urljoin(ROOT, link["href"])))
    if not entries:
        raise ValueError("研招网目录没有找到招生单位")
    # 页码条同时有往前、往后和末页链接，取大于本页的最小偏移。
    offsets = [int(m[1]) for a in page.select(".ch-page a[href]")
               if (m := re.search(r"[?&]start=(\d+)", a["href"])) and int(m[1]) > offset]
    return entries, min(offsets, default=0)


def _announcements(school, region, url):
    table = _page(url).select_one("table.ch-table")
    if table is None:
        raise ValueError("研招网没有返回招生简章表格")
    items = []
    for link in table.select('a[href^="/sch/viewZszc--"]'):
        title = link.get_text(strip=True)
        if is_baoyan_relevant(title):
            items.append(dict(school=school, region=region, title=title, url=urljoin(ROOT, link["href"])))
    return items


def catalog():
    return db.q("SELECT * FROM national_checks ORDER BY school")


def collect():
    db.execute("""CREATE TABLE IF NOT EXISTS national_checks(
        school TEXT PRIMARY KEY, status TEXT, checked_at TEXT, error TEXT, matched INTEGER)""")
    schools = json.loads(config.SOURCES_FILE.with_name("universities.json").read_text(encoding="utf8"))
    regions = {row["school"]: row["region"] for row in schools}
    entries, following = _directory(db.get_setting("national_offset", 0))
    for school, url in entries:
        error = ""
        try:
            items = _announcements(school, regions.get(school, ""), url)
        except (requests.RequestException, ValueError) as exc:
            error = str(exc)[:300]
            items = []
        # 消费方入库失败时保留本页进度，重启后按原文链接去重。
        yield from items
        db.execute("INSERT OR REPLACE INTO national_checks VALUES(?,?,?,?,?)",
                   (school, "失败" if error else "已检查", db.now_iso(), error, len(items)))
    db.set_setting("national_offset", following)

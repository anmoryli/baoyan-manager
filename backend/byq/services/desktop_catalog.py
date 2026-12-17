"""桌面端每次看一个研招网页。先看本轮首页，历史页每校每轮补一页。"""
import json
import logging
import re
import time
from email.utils import parsedate_to_datetime
from functools import lru_cache
from urllib.parse import urljoin

import requests

from .. import db, config
from . import national

LOG = logging.getLogger(__name__)
KEY = "desktop_catalog_cursor"


def _init():
    db.execute("""CREATE TABLE IF NOT EXISTS desktop_checks(
        school TEXT PRIMARY KEY, history TEXT, failures INTEGER, retry_at REAL,
        retry_url TEXT, error TEXT, checked_at TEXT)""")


def summary():
    _init()
    state = db.get_setting(KEY, {})
    counts = db.q1("""SELECT COUNT(*) discovered, COUNT(CASE WHEN failures>0 THEN 1 END) failed,
                    COUNT(CASE WHEN failures=0 THEN 1 END) checked FROM desktop_checks""")
    return dict(counts, cycles=state.get("cycles", 0), last_school=state.get("last_school", ""),
                updated_at=state.get("updated_at", ""))


@lru_cache(maxsize=1)
def regions():
    rows = json.loads(config.SOURCES_FILE.with_name("universities.json").read_text(encoding="utf8"))
    return {r["school"]: r["region"] for r in rows}


def _date(value):
    # 研招网常用 Mon Sep 25 08:56:29 CST 2023，保留页面当地日期。
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        match = re.search(r"\d{4}-\d{2}-\d{2}", value)
        return match[0] if match else None


def _read(school, url):
    page = national._page(url)
    table = page.select_one("table.ch-table")
    if table is None:
        raise ValueError("研招网没有返回招生简章表格")
    items = []
    for link in table.select('a[href^="/sch/viewZszc--"]'):
        title = link.get_text(strip=True)
        if national.is_baoyan_relevant(title):
            row = link.find_parent("tr")
            date = row.select_one("td:last-child") if row else None
            items.append(dict(title=title, school=school, region=regions().get(school, ""),
                              url=urljoin(national.ROOT, link["href"]),
                              date=_date(date.get_text(strip=True)) if date else None))
    # 只接受同一学校、同一栏目的更大偏移，忽略上一页和其他栏目。
    current = re.search(r"start-(\d+)\.dhtml$", url)
    offsets = []
    if current:
        for a in page.select('.ch-page a[href^="/sch/listZszc--"]'):
            target = urljoin(national.ROOT, a["href"])
            if target.startswith(url[:current.start()]):
                m = re.search(r"start-(\d+)\.dhtml$", target)
                if m and int(m[1]) > int(current[1]):
                    offsets.append((int(m[1]), target))
    return items, min(offsets)[1] if offsets else ""


def _backoff(count):
    return time.time() + min(1800, 60 * 2 ** min(count - 1, 5))


def step():
    """同一时刻只由一个采集线程调用。调用方写完本页记录后才提交游标。"""
    _init()
    state = db.get_setting(KEY, {})
    queue = state.setdefault("queue", [])
    retry = db.q1("""SELECT * FROM desktop_checks WHERE failures>0 AND retry_at<=?
                    ORDER BY retry_at LIMIT 1""", (time.time(),))
    # 多所学校一起超时时，每次重试后继续处理正常队列，避免新学校一直排队。
    if state.pop("retried", False) and (queue or state.get("retry_at", 0) <= time.time()):
        retry = None
    if retry:
        state["retried"] = True
        school, url, history = retry["school"], retry["retry_url"], retry["retry_url"] == retry["history"]
    elif not queue:
        if state.get("retry_at", 0) > time.time():
            return
        try:
            entries, offset = national._directory(state.get("offset", 0))
        except (requests.RequestException, ValueError) as exc:
            count = state.get("failures", 0) + 1
            # 招生单位减少后，之前的尾页可能消失，重新从首页读取最新目录。
            if count >= 3 and isinstance(exc, ValueError):
                state["offset"] = 0
            state.update(failures=count, retry_at=_backoff(count), error=str(exc)[:250])
            db.set_setting(KEY, state)
            raise
        db.executemany("INSERT OR IGNORE INTO desktop_checks(school, failures) VALUES(?,NULL)",
                       [(name,) for name, _ in entries])
        state.update(queue=[[name, link, False] for name, link in entries],
                     offset=offset, failures=0, retry_at=0, error="")
        db.set_setting(KEY, state)
        return
    else:
        school, url, history = queue.pop(0)

    old = db.q1("SELECT * FROM desktop_checks WHERE school=?", (school,))
    # 历史页持续失效时，下轮仍查本校首页，沿新分页链接重新补抓。
    changed = not retry and not history and old["failures"] and (
        old["retry_url"] != url or old["failures"] >= 3)
    if retry or not old["failures"] or changed:
        try:
            items, following = _read(school, url)
        except (requests.RequestException, ValueError) as exc:
            failures = (old["failures"] or 0) + 1
            LOG.warning("研招网读取失败 %s %s", school, type(exc).__name__)
            db.execute("""UPDATE desktop_checks SET failures=?,retry_at=?,retry_url=?,error=?,checked_at=?
                          WHERE school=?""", (failures, _backoff(failures), url, str(exc)[:250], db.now_iso(), school))
        else:
            yield from items
            if not history and following:
                if not changed:
                    following = old["history"] or following
                if not retry:
                    queue.append([school, following, True])
            db.execute("""UPDATE desktop_checks SET failures=0,history=?,error='',checked_at=?
                          WHERE school=?""", (following, db.now_iso(), school))
        state.update(last_school=school, updated_at=db.now_iso())
    if not retry and not queue and not state["offset"]:
        state["cycles"] = state.get("cycles", 0) + 1
    db.set_setting(KEY, state)

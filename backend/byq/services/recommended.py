"""研招网推免招生简章。首页每轮刷新，历史简章逐页补齐。"""
import json
import re
import time
from urllib.parse import urljoin, urlsplit

from .. import config, db
from .national import _page

ROOT = "https://yz.chsi.com.cn/kyzx/zsjz/tmjz/"
CURSOR = "recommended_offset"


def _read(offset, regions):
    page = _page(ROOT + (f"?start={offset}" if offset else ""))
    rows = page.select("li:has(div.title):has(div.time)")
    if not rows:
        raise ValueError("研招网推免专栏未返回简章列表")
    items = []
    for row in rows:
        title = row.select_one("div.title").get_text(strip=True)
        date = row.select_one("div.time").get_text(strip=True)
        # 外层链接是研招网转载页，内层链接才是学校原文。
        for link in reversed(row.select("div.title a[href]")):
            url = urljoin(ROOT, link["href"].strip())
            parsed = urlsplit(url)
            if parsed.scheme in ("http", "https") and parsed.hostname and url != ROOT:
                break
        else:
            raise ValueError("研招网推免简章缺少原文链接")
        if not title or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError("研招网推免简章标题或日期异常")
        # 研究所等单位可能不在高校名录内，保留标题和原文供检索。
        school = next((name for name in regions if name in title), "")
        items.append(dict(school=school, region=regions.get(school, ""), title=title, url=url, date=date))

    # 末页仍带有超出范围的“下一页”链接，要同时核对末页偏移。
    links = {}
    for a in page.select(".page a[href]"):
        match = re.search(r"[?&]start=(\d+)", a["href"])
        if match:
            links[a.get_text(strip=True)] = int(match[1])
    following = links.get("下一页", 0)
    last = links.get("末页", following)
    if offset < last and not offset < following <= last:
        raise ValueError("研招网推免专栏分页异常")
    return items, following if offset < last else 0, last


def collect():
    catalog = json.loads(config.SOURCES_FILE.with_name("universities.json").read_text("utf8"))
    # 校名可能彼此包含，长名称优先，例如北京大学医学部与北京大学。
    regions = {r["school"]: r["region"] for r in sorted(catalog, key=lambda r: -len(r["school"]))}
    items, first, last = _read(0, regions)
    yield from items
    cursor = db.get_setting(CURSOR, 0)
    if first:
        time.sleep(1)
        history, following, _ = _read(cursor if first <= cursor <= last else first, regions)
        yield from history
        # 只有消费方把整页处理完，才会执行到这里。
        db.set_setting(CURSOR, following or first)

"""在项目内置的高校官网上核实通知。只读公开页面，检索词和档案留在本机。"""
import asyncio
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from . import notices

_SOURCES = json.loads((Path(__file__).resolve().parents[1] / "data/sources.json").read_text(encoding="utf8"))
_SOURCES.extend([
    dict(school="西南民族大学", college="计算机科学与工程学院", list_url="https://jkxy.swun.edu.cn/"),
    dict(school="西南民族大学", college="", list_url="https://jwc.swun.edu.cn/"),
])
_TOPIC = re.compile("推免|推荐免试|免试攻读|优秀大学生夏令营")
_EXCLUDE = re.compile("名单|公示|拟录取|成绩查询|公费师范|非全日制|调剂|结果公告|统考")
_YEAR = re.compile(r"(20\d{2})\s*[届年]")
_LIMIT = 4 * 1024 * 1024


def _official(school, url):
    # 从内置站点取该校专属域，不信任通知、用户或模型提供的任意外链。
    if not school or not url or re.search(r"[\s\\]",url):
        return False
    try:
        p = urlsplit(url)
        if p.scheme != "https" or p.username is not None or p.port not in (None,443):
            return False
        host = p.hostname or ""
        if not re.fullmatch("[a-z0-9.-]+",host):
            return False
        for source in _SOURCES:
            if source["school"] == school:
                domain = ".".join(urlsplit(source["list_url"]).hostname.split(".")[-3:])
                if domain.endswith(".edu.cn") and (host==domain or host.endswith("."+domain)):
                    return True
    except ValueError:
        return False
    return False


def _stop(cancel):
    if cancel and cancel.is_set():
        raise asyncio.CancelledError


def _fetch(school, url, cancel):
    for _ in range(3):
        _stop(cancel)
        if not _official(school,url):
            raise ValueError("链接超出该校官网范围")
        with requests.get(url, stream=True, allow_redirects=False, timeout=(3,5)) as response:
            if response.is_redirect:
                url = urljoin(url,response.headers["Location"])
                continue
            response.raise_for_status()
            raw = bytearray()
            for block in response.iter_content(65536):
                _stop(cancel)
                raw.extend(block)
                if len(raw)>_LIMIT:
                    raise ValueError("公告超过读取上限")
        break
    else:
        raise ValueError("公告跳转过多")
    if raw.startswith(b"%PDF"):
        import pymupdf
        with pymupdf.open(stream=bytes(raw),filetype="pdf") as doc:
            if len(doc)>40:
                raise ValueError("公告页数超出范围")
            body = "\n".join(p.get_text(sort=True) for p in doc).strip()
            return url, "".join(body.splitlines()[:3]), body, []
    soup = BeautifulSoup(bytes(raw),"html.parser")
    for tag in soup(["script","style","iframe","noscript"]):
        tag.decompose()
    title = soup.select_one("h1, .arti_title, .article-title, .news_title") or soup.title
    node = soup.select_one(".wp_articlecontent, #vsb_content, article, .article-content") or soup.body or soup
    links = [(a.get_text(strip=True) or a.get("title",""),urljoin(url,a["href"])) for a in soup.select("a[href]")]
    return url, title.get_text(strip=True) if title else "", node.get_text("\n",strip=True), links


def _matches(title,purpose):
    if not _TOPIC.search(title) or _EXCLUDE.search(title):
        return False
    if purpose=="policy":
        return not re.search("接收|招收|招生|预报名|夏令营",title) and bool(re.search("推荐|遴选|推免工作|实施细则|加分",title))
    return bool(re.search("接收|招收|招生|预报名|夏令营|推免生复试|推免生申请",title))


def _dept(name):
    return re.sub(r"科学与工程|科学与技术|学院|学部|\s|^\d+", "", name or "")


def _materials(text):
    # 有些官网只用一段文字列出多项材料，先按编号换行再按原顺序提取。
    text = re.sub(r"(?<!\d)(?=[（(]\d{1,2}[）)]|\d{1,2}、|[①②③④⑤⑥⑦⑧⑨⑩])","\n",text)
    heading = re.search(r"(?:申请材料|提交材料|报名材料|附件材料|材料清单|材料要求|(?:提交|提供)(?:以下|的)材料)(?:如下|包括)?\s*(?=[：:\n（(①\d])", text)
    if not heading:
        return []
    items = notices.extract_materials(text[heading.start():])
    return items if any(k in item for item in items for k in notices.MATERIAL_KEYWORDS) else []


def _fallback(n):
    return dict(n, verified=False, text="", conditions=[], materials=[], stage=n.get("stage",""),
                apply_end=n.get("apply_end"), college=n.get("college",""), year=n.get("year"))


def _read(n, purpose, cancel):
    result = _fallback(n)
    try:
        url,title,text,links = _fetch(n["school"],n["url"],cancel)
    except (ValueError,requests.RequestException,RuntimeError) as exc:
        logging.warning("官网读取失败 school=%s error=%s",n["school"],type(exc).__name__)
        return result,[]
    year = _YEAR.search(title)
    college = _dept(n.get("college"))
    if (len(text)<40 or not _matches(title,purpose) or
            (n.get("year") and (not year or year[1]!=str(n["year"]))) or
            (college and college not in _dept(title+text[:220]))):
        return result,links
    if re.search("各院系|汇总|一览表",title):
        return result,links
    _,deadline,_ = notices.extract_apply_window(text,n.get("published_at"))
    # 学院简称只用于匹配，展示和材料授权使用官网标题里的全称。
    dept_name = n.get("college") or ""
    if college:
        match = re.search(re.escape(college)+r"(?:科学与技术|科学与工程)?学院", title)
        if match:
            dept_name = match[0]
    result.update(title=title,url=url,text=text[:30000],verified=True,college=dept_name,
                  year=int(year[1]) if year else None, conditions=notices.extract_conditions(text),
                  materials=_materials(text),apply_end=deadline,
                  stage=notices.stage_of(notices.guess_category(title),title))
    return result,links


def verify(notice,cancel=None):
    """在线核对单条接收通知。失败时清空条件，防止把缓存展示为已核验。"""
    return _read(notice,"apply",cancel)[0]


def search(school, college="", year="", purpose="apply", cancel=None):
    """先查本机通知，再从学校入口找新通知和目标院系细则。"""
    _stop(cancel)
    if purpose not in ("apply","policy"):
        raise ValueError("请指定接收或校内推荐")
    year = str(year or "")
    deadline = time.monotonic()+15
    dept = _dept(college)
    entries = [s for s in _SOURCES if s["school"]==school and
               (not s.get("college") or not dept or dept in _dept(s["college"]))]
    entries.sort(key=lambda s: not bool(s.get("college") and dept))
    queue, verified, fallback, seen = [], [], [], set()

    def add(title,url,group=False):
        if not _official(school,url) or url in seen:
            return
        if year and _YEAR.search(title) and _YEAR.search(title)[1]!=year:
            return
        if group or _matches(title,purpose):
            target = dict(school=school,college=college,year=year or None,title=title,url=url)
            if group and dept and dept in _dept(title):
                queue.insert(0,target)
            else:
                queue.append(target)
            seen.add(url)

    for item in notices.search(dict(q=school,per_page=60))["items"]:
        if item.get("school")==school and (not dept or not item.get("college") or dept in _dept(item["college"])):
            add(item["title"],item["url"])

    for source in entries[:3]:
        if time.monotonic()>=deadline:
            break
        url = re.sub("^http:", "https:",source["list_url"])
        if not _official(school,url):
            continue
        fallback.append(_fallback(dict(school=school,college=source.get("college",""),title="学校官网入口",url=url)))
        try:
            _,_,_,links = _fetch(school,url,cancel)
        except (ValueError,requests.RequestException,RuntimeError) as exc:
            logging.warning("官网入口访问失败 school=%s error=%s",school,type(exc).__name__)
            continue
        for label,link in links:
            add(label,link, purpose=="policy" and label in ("通知公告","教务通知","推免工作"))

    for _ in range(7):
        if not queue or len(verified)>=3 or time.monotonic()>=deadline:
            break
        _stop(cancel)
        n = queue.pop(0)
        item,links = _read(n,purpose,cancel)
        if item["verified"]:
            verified.append(item)
        else:
            fallback.insert(0,item)
        # 华东师大等学校会把各院系通知放在汇总页，顺着学院名进入正文。
        for label,link in links:
            add(label,link, bool(dept and dept in _dept(label) and "学院" in label))
    return sorted(verified,key=lambda n:n.get("year") or 0,reverse=True) or fallback[:3]

"""通用网页采集器：列表页 → 通知条目；详情页 → 正文。

数据源通过 sources.json 配置（CSS 选择器），新增学校只需增加一条配置。
"""
from __future__ import annotations

import re
import time
import warnings
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "spm", "from", "_t", "timestamp", "rnd"}
_host_last: dict[str, float] = {}
MIN_INTERVAL = 1.0


class FetchError(Exception):
    pass


def norm_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
    except Exception:
        return url.strip()
    query = "&".join(
        kv for kv in parts.query.split("&") if kv and kv.split("=", 1)[0] not in TRACKING_PARAMS
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _polite(host: str) -> None:
    last = _host_last.get(host, 0.0)
    wait = MIN_INTERVAL - (time.time() - last)
    if wait > 0:
        time.sleep(wait)
    _host_last[host] = time.time()


NON_HTML_EXT = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".rar", ".jpg", ".jpeg", ".png", ".mp4")
SKIP_HOSTS = ("mp.weixin.qq.com", "www.sdzk.cn", "www.sceea.cn")


def fetchable(url: str) -> bool:
    """详情页是否是可解析的网页（PDF、外链公众号等只保存标题）。"""
    try:
        p = urlsplit(url)
    except Exception:
        return False
    if any(p.path.lower().endswith(e) for e in NON_HTML_EXT):
        return False
    if p.netloc.lower() in SKIP_HOSTS:
        return False
    return True


def fetch(url: str, etag: str | None = None, last_modified: str | None = None, timeout: int = 20, retries: int = 2, extra_headers: dict | None = None) -> dict:
    """返回 {status, text, etag, last_modified, url, insecure}。304 表示未变化。"""
    headers = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "zh-CN,zh;q=0.9"}
    if extra_headers:
        headers.update({str(k): str(v) for k, v in extra_headers.items()})
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    host = urlsplit(url).netloc
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        _polite(host)
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        except requests.exceptions.SSLError as e:
            last_err = e
            try:
                import urllib3

                urllib3.disable_warnings()
                resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=False)
                return _finish(resp, insecure=True)
            except Exception as e2:  # noqa: BLE001
                last_err = e2
                resp = None
        except Exception as e:  # noqa: BLE001
            last_err = e
            resp = None
        if resp is not None:
            return _finish(resp)
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"无法访问：{type(last_err).__name__}: {last_err}")


def _finish(resp: requests.Response, insecure: bool = False) -> dict:
    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code == 304:
        return {"status": 304, "text": "", "etag": resp.headers.get("ETag"), "last_modified": resp.headers.get("Last-Modified"), "url": resp.url, "insecure": insecure}
    if resp.status_code >= 400:
        raise FetchError(f"HTTP {resp.status_code}")
    if "json" in ctype:
        return {"status": resp.status_code, "text": resp.text, "json": resp.json(), "etag": resp.headers.get("ETag"), "last_modified": resp.headers.get("Last-Modified"), "url": resp.url, "insecure": insecure}
    if "pdf" in ctype.lower() or "octet-stream" in ctype.lower():
        raise FetchError("该链接返回的是文件而不是网页")
    raw = resp.content
    enc = None
    m = re.search(rb'charset=["\']?\s*([A-Za-z0-9_\-]+)', raw[:4096])
    if m:
        enc = m.group(1).decode("ascii", "ignore")
    if not enc:
        m2 = re.search(r"charset=([A-Za-z0-9_\-]+)", ctype)
        if m2:
            enc = m2.group(1)
    text = None
    for candidate in ([enc] if enc else []) + ["utf-8", "gb18030"]:
        if not candidate:
            continue
        try:
            text = raw.decode(candidate)
            break
        except Exception:
            continue
    if text is None:
        try:
            from charset_normalizer import from_bytes

            best = from_bytes(raw).best()
            text = str(best) if best is not None else raw.decode("utf-8", "ignore")
        except Exception:
            text = raw.decode("utf-8", "ignore")
    return {"status": resp.status_code, "text": text, "etag": resp.headers.get("ETag"), "last_modified": resp.headers.get("Last-Modified"), "url": resp.url, "insecure": insecure}


def soup_of(html: str) -> BeautifulSoup:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return BeautifulSoup(html, "lxml")
        except Exception:
            return BeautifulSoup(html, "html.parser")


def _text_of(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node else ""


def _select_one(row, selector: str | None):
    if not selector:
        return None
    try:
        return row.select_one(selector)
    except Exception:
        return None


def parse_date_text(text: str, fmt: str | None = None, regex: str | None = None) -> str | None:
    """把列表页的日期文本解析为 YYYY-MM-DD。"""
    if not text:
        return None
    text = text.strip()
    if regex:
        m = re.search(regex, text)
        if m:
            g = m.groupdict()
            if g.get("y") and g.get("m") and g.get("d"):
                return f"{int(g['y']):04d}-{int(g['m']):02d}-{int(g['d']):02d}"
    if fmt:
        for cand in (text, text.split()[0]):
            try:
                return time.strftime("%Y-%m-%d", time.strptime(cand, fmt))
            except Exception:
                continue
    m = re.search(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?", text)
    if m:
        return f"{time.localtime().tm_year:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return None


def _next_link(html: str, url: str, page: int) -> str | None:
    # 有些学校的页码是倒序的，优先跟着官网的下页链接走。
    numeric = None
    for a in soup_of(html).select("a[href]"):
        href = a["href"].strip()
        if not href or href.startswith("#"):
            continue
        target = norm_url(urljoin(url, href))
        parts = urlsplit(target)
        if parts.scheme not in ("http", "https") or parts.netloc != urlsplit(url).netloc:
            continue
        label = "".join(a.get_text().split()).strip("»›>→")
        if label in ("下一页", "下页", "下一頁", "Next") or "next" in (a.get("rel") or []):
            return target
        if label in (str(page + 1), f"页面{page + 1}") and re.search(r"\d+(?:\.s?html?)?$", target):
            numeric = target
    return numeric


def fetch_list(source: dict) -> dict:
    """抓取列表页。返回 {items:[{url,title,date}], etag, last_modified, not_modified}。"""
    cfg = source.get("config") or {}
    list_url = source["list_url"]
    pages = max(1, min(int(cfg.get("max_pages") or 1), 100))
    template = cfg.get("page_url_template")
    page_start = int(cfg.get("page_start", 1))
    extra_headers = cfg.get("extra_headers") or None
    items: list[dict] = []
    etag = last_modified = None
    res: dict = {}
    visited, error, nxt = set(), "", None
    cursor = source.get("cursor") or {}
    page = 1
    for i in range(pages):
        if i == 0:
            url = list_url
        elif i == 1 and nxt and cursor.get("url") and urlsplit(cursor["url"]).netloc == urlsplit(list_url).netloc:
            # 每轮都看首页；历史页沿上次停下的位置继续。
            url, page = cursor["url"], cursor["page"]
        elif nxt:
            url = nxt
        elif template and not cfg.get("auto_page"):
            url = template.replace("{page}", str(page_start + i))
        else:
            break
        if norm_url(url) in visited:
            error = f"分页链接循环：{url}"
            break
        visited.add(norm_url(url))
        try:
            # 首页未变时，后页仍可能补发公告，上次未完成的正文也需要重试。
            res = fetch(url, extra_headers=extra_headers)
        except FetchError as exc:
            if not i:
                raise
            error = f"第 {i + 1} 页抓取失败：{exc}"
            break
        if not i:
            etag, last_modified = res.get("etag"), res.get("last_modified")
        if "json" in res:
            page_items = _parse_json_list(res["json"], cfg, url)
            items.extend(page_items)
            # 接口返回总条数时，按实际页数停止，避免只抓首页或空转剩余页。
            total = res["json"].get("data", {}).get("total") if isinstance(res["json"], dict) and isinstance(res["json"].get("data"), dict) else None
            size = int(cfg.get("page_size") or 20)
            if total is not None and page >= (int(total) + size - 1) // size:
                nxt = None
                break
            if not page_items:
                nxt = None
                break
            nxt = template.replace("{page}", str(page_start + page)) if template else None
            page += 1
        else:
            page_items = _parse_html_list(res["text"], cfg, url)
            nxt = _next_link(res["text"], url, page)
            page += 1
            previous = {old["url"] for old in items}
            if page_items and all(it["url"] in previous for it in page_items):
                error = f"第 {i + 1} 页内容重复"
                break
            items.extend(page_items)
            if not page_items:
                error = f"第 {i + 1} 页为空，请检查解析规则"
                break
    if not items:
        raise FetchError("列表为空，请检查官网栏目和解析规则")
    # 去重（同一 URL 只保留一次）
    seen, out = set(), []
    for it in items:
        u = norm_url(it["url"])
        if u in seen:
            continue
        seen.add(u)
        it["url"] = u
        out.append(it)
    resume = {"url": nxt, "page": page} if nxt and not error and nxt not in visited else {}
    return {"items": out, "etag": etag, "last_modified": last_modified, "not_modified": False, "insecure": res.get("insecure"), "error": error, "pages": len(visited), "cursor": resume}


def _parse_html_list(html: str, cfg: dict, base_url: str) -> list[dict]:
    soup = soup_of(html)
    rows = soup.select(cfg.get("item_selector") or "a")
    out = []
    for row in rows:
        link_node = _select_one(row, cfg.get("link_selector")) if cfg.get("link_selector") else (row if row.name == "a" else row.find("a"))
        if not link_node:
            continue
        href = link_node.get("href")
        if not href or href.startswith("javascript:") or href.startswith("#"):
            continue
        title_node = _select_one(row, cfg.get("title_selector")) if cfg.get("title_selector") else link_node
        # 列表页的可见标题常被 CSS 截断，<a> 的 title 属性里是完整标题
        title = (link_node.get("title") or "").strip() or _text_of(title_node)
        if not title:
            continue
        date_text = ""
        if cfg.get("date_selector"):
            dn = _select_one(row, cfg.get("date_selector"))
            date_text = _text_of(dn)
        if not date_text and cfg.get("date_attr"):
            date_text = (title_node.get(cfg["date_attr"]) if title_node else "") or (link_node.get(cfg["date_attr"]) or "")
        out.append({"url": urljoin(base_url, href), "title": title, "date": parse_date_text(date_text, cfg.get("date_format"), cfg.get("date_regex"))})
    return out


def _parse_json_list(data, cfg: dict, base_url: str) -> list[dict]:
    path = cfg.get("json_items_path") or ""
    node = data
    for key in [k for k in path.split(".") if k]:
        if isinstance(node, dict):
            node = node.get(key)
        elif isinstance(node, list) and key.isdigit():
            node = node[int(key)]
    if not isinstance(node, list):
        return []
    out = []
    for it in node:
        if not isinstance(it, dict):
            continue
        title = str(it.get(cfg.get("json_title_key") or "title", "")).strip()
        href = str(it.get(cfg.get("json_url_key") or "url", "")).strip()
        if not title or not href:
            continue
        date_text = str(it.get(cfg.get("json_date_key") or "date", "")).strip()
        item = {"url": urljoin(base_url, href), "title": title, "date": parse_date_text(date_text, cfg.get("date_format"), cfg.get("date_regex"))}
        for field, key in (("school", "json_school_key"), ("college", "json_college_key"), ("stage", "json_stage_key"), ("region", "json_region_key"), ("year", "json_year_key")):
            if cfg.get(key) and it.get(cfg[key]) not in (None, ""):
                item[field] = it.get(cfg[key])
        out.append(item)
    return out


def fetch_detail(url: str, cfg: dict) -> dict:
    res = fetch(url, extra_headers=cfg.get("extra_headers") or None)
    if res["status"] == 304:
        return {"not_modified": True}
    soup = soup_of(res["text"])
    for tag in soup(["script", "style", "noscript", "iframe"]):
        tag.decompose()
    node = None
    sel = cfg.get("detail_selector")
    if sel:
        try:
            node = soup.select_one(sel)
        except Exception:
            node = None
    if node is None:
        node = soup.body or soup
    text = node.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    date_text = ""
    if cfg.get("detail_date_selector"):
        try:
            date_text = _text_of(soup.select_one(cfg["detail_date_selector"]))
        except Exception:
            date_text = ""
    links = []
    for a in node.find_all("a", href=True):
        href = a.get("href", "")
        if href.startswith("http") or href.startswith("/") or href.startswith(".."):
            links.append({"url": urljoin(res["url"], href), "text": _text_of(a)[:60]})
    # 正文可能是内嵌 PDF（VSB / Webplus 的播放器），此时容器里没有文字
    pdf_url = ""
    m = re.search(r"""["'(]([^"'()\s]+\.pdf)["')]""", res["text"], re.I)
    if m:
        pdf_url = urljoin(res["url"], m.group(1))
    return {"text": text, "html": res["text"], "date": parse_date_text(date_text), "links": links, "url": res["url"], "insecure": res.get("insecure"), "pdf_url": pdf_url}

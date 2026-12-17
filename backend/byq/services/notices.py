"""通知解析、入库、去重、改期检测与影响分析。

原则：招生条件、材料要求和截止时间都来自官方原文；原文只写日期就保留日期，
时间缺失标注“官网未注明”。聚合站只用于发现，不作为条件来源。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .. import config, db
from . import scraper

PROVINCES = [
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江", "江苏", "浙江", "安徽", "福建", "江西", "山东",
    "河南", "湖北", "湖南", "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾", "内蒙古", "广西", "西藏",
    "宁夏", "新疆", "香港", "澳门",
]
DISCIPLINES = [
    "计算机科学与技术", "软件工程", "人工智能", "电子信息", "通信工程", "自动化", "控制科学与工程", "数据科学", "大数据",
    "网络空间安全", "信息安全", "集成电路", "微电子", "电气工程", "机械工程", "车辆工程", "航空航天", "材料科学", "土木工程",
    "化学工程", "生物医学工程", "生物科学", "数学", "统计", "物理", "化学", "金融", "会计", "经济学", "法学", "教育学",
    "心理学", "新闻传播", "外国语", "临床医学", "药学", "管理科学", "工业工程", "光学工程", "仪器科学", "地理信息",
]
CATEGORY_RULES = [
    ("夏令营", ["夏令营", "暑期学校", "暑期营"]),
    ("预推免", ["预推免", "预报名", "推免生预报名", "接收推免生", "推免生接收", "推免"]),
    ("复试", ["复试", "考核", "面试", "笔试"]),
    ("待录取", ["待录取", "拟录取", "录取确认"]),
    ("招生简章", ["招生简章", "专业目录", "招生专业", "简章"]),
]
CHANGE_WORDS = ["延期", "调整", "延长", "更正", "补充", "变更", "修改", "更新"]
NATIONAL_SYSTEM = "https://yz.chsi.com.cn/tm/"
MATERIAL_KEYWORDS = [
    "成绩单", "排名证明", "个人陈述", "个人简历", "简历", "推荐信", "英语成绩", "四六级", "获奖证书", "竞赛证书", "科研",
    "论文", "专利", "身份证", "学生证", "申请表", "报名表", "体检表", "政审表", "承诺书", "扫描件", "成绩证明", "自述",
]
# 与保研直接相关的关键词。通知栏里常混有统考、博士招生等无关公告，默认只展示保研相关的。
SECTION_STOPS = ["联系方式", "注意事项", "其他事项", "考核方式", "时间安排", "录取办法", "咨询方式", "监督", "报名方式", "报名时间", "申请条件", "申请资格"]


# ---------------------------------------------------------------- 数据源


def load_builtin_sources() -> int:
    if not config.SOURCES_FILE.exists():
        return 0
    try:
        data = json.loads(config.SOURCES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return 0
    n = 0
    for s in data:
        cfg = {k: v for k, v in s.items() if k not in ("id", "name", "school", "college", "kind", "region", "tags", "disciplines", "list_url")}
        db.execute(
            """INSERT INTO sources(id, name, school, college, kind, region, tags, disciplines, list_url, config, is_builtin)
               VALUES(?,?,?,?,?,?,?,?,?,?,1)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name, school=excluded.school, college=excluded.college,
                 kind=excluded.kind, region=excluded.region, tags=excluded.tags, disciplines=excluded.disciplines,
                 list_url=excluded.list_url, config=excluded.config""",
            (
                s["id"], s.get("name", s["id"]), s.get("school", ""), s.get("college", ""), s.get("kind", "grad_school"),
                s.get("region", ""), db.jdumps(s.get("tags", [])), db.jdumps(s.get("disciplines", [])), s["list_url"], db.jdumps(cfg),
            ),
        )
        n += 1
    return n


def source_dict(row: dict) -> dict:
    out = dict(row)
    out["tags"] = db.jloads(row.get("tags"), [])
    out["disciplines"] = db.jloads(row.get("disciplines"), [])
    out["config"] = db.jloads(row.get("config"), {})
    out["enabled"] = bool(row.get("enabled"))
    return out


def get_source(source_id: str) -> dict | None:
    row = db.q1("SELECT * FROM sources WHERE id=?", (source_id,))
    return source_dict(row) if row else None


# ---------------------------------------------------------------- 日期与字段解析

_DATE_PATTERNS = [
    re.compile(r"(?P<y>20\d{2})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日(?P<t>\s*(?P<hh>\d{1,2})\s*[:：时点]\s*(?P<mm>\d{1,2})?\s*分?)?"),
    re.compile(r"(?P<y>20\d{2})\s*[-/.]\s*(?P<m>\d{1,2})\s*[-/.]\s*(?P<d>\d{1,2})(?P<t>\s*(?P<hh>\d{1,2})\s*[:：]\s*(?P<mm>\d{1,2}))?"),
    re.compile(r"(?<![\d年])(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日(?P<t>\s*(?P<hh>\d{1,2})\s*[:：时点]\s*(?P<mm>\d{1,2})?\s*分?)?"),
]


def find_dates(text: str, default_year: int | None = None) -> list[dict]:
    """按出现顺序找出日期。没写年份的日期沿用前一个日期的年份；月份更早时视为跨年（“2026年12月5日至1月15日”）。"""
    found: list[dict] = []
    occupied: list[tuple[int, int]] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in occupied):
                continue
            g = m.groupdict()
            month, day = int(g["m"]), int(g["d"])
            if not (1 <= month <= 12 and 1 <= day <= 31):
                continue
            hh, mm = g.get("hh"), g.get("mm")
            t = None
            if hh is not None:
                h = int(hh)
                if 0 <= h <= 24:
                    t = f"{h:02d}:{int(mm) if mm else 0:02d}"
            occupied.append((m.start(), m.end()))
            found.append({"pos": m.start(), "y": int(g["y"]) if g.get("y") else None, "m": month, "d": day, "time": t, "raw": m.group(0).strip()})
    found.sort(key=lambda f: f["pos"])
    out: list[dict] = []
    prev: tuple[int, int, int] | None = None
    for f in found:
        if f["y"]:
            year = f["y"]
        elif prev:
            year = prev[0] + (1 if (f["m"], f["d"]) < (prev[1], prev[2]) else 0)
        else:
            year = default_year or time.localtime().tm_year
        out.append({"pos": f["pos"], "date": f"{year:04d}-{f['m']:02d}-{f['d']:02d}", "time": f["time"], "raw": f["raw"]})
        prev = (year, f["m"], f["d"])
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。；;\n]+", text) if s.strip()]


def extract_apply_window(text: str, published: str | None) -> tuple[str | None, str | None, str]:
    """返回 (apply_start, apply_end, deadline_time_note)。"""
    default_year = int(published[:4]) if published and published[:4].isdigit() else time.localtime().tm_year
    best = None
    best_score = -1
    for s in _sentences(text):
        if len(s) > 220:
            continue
        has_range_kw = any(k in s for k in ("报名时间", "申请时间", "提交时间", "申报时间", "报名日期", "报名起止", "申请日期"))
        has_end_kw = any(k in s for k in ("截止", "截至", "之前", "以前", "前提交", "前完成", "即日起至", "至"))
        if not (has_range_kw or has_end_kw):
            continue
        dates = find_dates(s, default_year)
        if not dates:
            continue
        score = (3 if has_range_kw else 0) + (2 if "截止" in s else 0) + min(len(dates), 2)
        if score > best_score:
            best_score = score
            best = (s, dates)
    if not best:
        return None, None, ""
    s, dates = best
    start = end = None
    if len(dates) >= 2:
        start, end = dates[0], dates[-1]
    else:
        only = dates[0]
        before = s[: max(0, only["pos"])]
        if any(k in before for k in ("截止", "截至", "至", "前", "以前")):
            end = only
        elif "即日起" in before or "开始" in before or before.rstrip().endswith("起"):
            start = only
        else:
            end = only
    note = ""
    if end and not end.get("time"):
        note = "官网未注明"
    return (start["date"] if start else None, end["date"] if end else None, note)


_COND_HEADER = re.compile(r"^(申请条件|申请资格|报名条件|报名资格|基本条件|申报条件|条件)[:：]?\s*")
_COND_NUM = re.compile(r"^[\(（]?\d{1,2}[\)）、.．]|^[①②③④⑤⑥⑦⑧⑨⑩]|^[-•·*▪]")
_COND_NOISE = ("材料", "报名时间", "截止", "联系", "邮箱", "电话", "地址", "附件", "报名方式")


def extract_conditions(text: str) -> list[str]:
    kws = ("申请条件", "申请资格", "报名条件", "报名资格", "基本条件", "申报条件", "申请者须", "申请人须", "须满足", "应满足", "需满足", "须为", "应为")
    hard = ("排名", "前", "英语", "六级", "四级", "雅思", "托福", "绩点", "GPA", "专业", "应届", "学士", "在校", "奖励", "处分")
    out: list[str] = []
    for s in _sentences(text):
        if not (6 <= len(s) <= 180):
            continue
        if any(n in s for n in _COND_NOISE) and not any(k in s for k in kws[:5]):
            continue
        s2 = _COND_HEADER.sub("", _COND_NUM.sub("", s.strip())).strip(" ：:、")
        s2 = re.sub(r"\s+", " ", s2)
        if len(s2) < 6:
            continue
        if any(k in s2 for k in kws) or any(h in s2 for h in hard):
            if s2 not in out:
                out.append(s2)
        if len(out) >= 10:
            break
    return out


def extract_materials(text: str) -> list[str]:
    m = re.search(r"(申请材料|提交材料|需提交的材料|需提供的材料|材料要求|报名材料|附件材料|材料清单|提交以下材料|需提交以下材料|提供以下材料)[：:）)]*", text)
    items: list[str] = []
    if m:
        section = text[m.end() : m.end() + 1800]
        for line in section.split("\n"):
            line = line.strip()
            if not line:
                continue
            if any(line.startswith(k) for k in SECTION_STOPS) and len(line) < 40:
                break
            # “三、报名时间”这类小节标题：不是材料项，也是材料清单的结束
            if re.match(r"^[一二三四五六七八九十]+[、.．]|^第[一二三四五六七八九十]+[部分条]", line) and not any(k in line for k in MATERIAL_KEYWORDS):
                if items:
                    break
                continue
            if len(line) > 90:
                if items:
                    break
                continue
            cleaned = re.sub(r"^[\(（]?\d+[\)）、.．]|^[①②③④⑤⑥⑦⑧⑨⑩]|^[-•·*▪]|^[a-zA-Z][.、）)]", "", line).strip(" ：:;；。.")
            # 过长的句子是正文描述而不是材料项（除非含材料关键词且没有句号）
            if len(cleaned) > 40 and ("。" in cleaned[:-1] or not any(k in cleaned for k in MATERIAL_KEYWORDS)):
                if items:
                    break
                continue
            if 2 <= len(cleaned) <= 60 and cleaned not in items:
                items.append(cleaned)
            if len(items) >= 12:
                break
    if not items:
        for line in text.split("\n"):
            line = line.strip()
            if 2 <= len(line) <= 40 and any(k in line for k in MATERIAL_KEYWORDS):
                cleaned = re.sub(r"^[\(（]?\d+[\)）、.．]|^[①②③④⑤⑥⑦⑧⑨⑩]|^[-•·*▪]", "", line).strip(" ：:;；。.")
                if cleaned and cleaned not in items:
                    items.append(cleaned)
            if len(items) >= 10:
                break
    return items


def material_category(text: str) -> str:
    for kw, cat in (
        ("成绩单", "成绩单"), ("排名", "排名证明"), ("个人陈述", "个人陈述"), ("自述", "个人陈述"), ("简历", "简历"),
        ("推荐信", "推荐信"), ("英语", "英语成绩"), ("六级", "英语成绩"), ("四级", "英语成绩"), ("雅思", "英语成绩"),
        ("托福", "英语成绩"), ("获奖", "获奖证书"), ("竞赛", "获奖证书"), ("科研", "科研证明"), ("论文", "科研证明"),
        ("专利", "科研证明"), ("身份证", "身份证明"), ("学生证", "身份证明"), ("申请表", "申请表"), ("报名表", "申请表"),
    ):
        if kw in text:
            return cat
    return "其他"


def guess_category(title: str) -> str:
    for cat, words in CATEGORY_RULES:
        if any(w in title for w in words):
            return cat
    return "通知公告"


def stage_of(category: str, title: str) -> str:
    if category == "夏令营":
        return "夏令营"
    if category == "预推免":
        return "预推免"
    if category == "复试":
        return "复试"
    if category == "待录取":
        return "待录取确认"
    if "推免服务系统" in title or "正式填报" in title or "填报志愿" in title:
        return "正式填报"
    return "其他"


def guess_year(title: str, text: str, published: str | None) -> int | None:
    m = re.search(r"(20\d{2})\s*年", title)
    if m:
        return int(m.group(1))
    m = re.search(r"(20\d{2})\s*年", text[:600])
    if m:
        return int(m.group(1))
    if published and published[:4].isdigit():
        return int(published[:4])
    return None


def guess_program(title: str, text: str, disciplines: list[str]) -> str:
    pool = list(dict.fromkeys((disciplines or []) + DISCIPLINES))
    for d in pool:
        if d in title:
            return d
    head = text[:800]
    for d in pool:
        if d in head:
            return d
    return ""


# 统考类公告（网报、报考点、准考证、初试）常顺带提到推免生，不算保研通知
NON_BAOYAN_MARKERS = ("全国硕士研究生招生考试", "统考", "报考点", "网报", "初试", "准考证", "考点", "现场确认", "网上确认")


def is_baoyan_relevant(title: str, text: str = "") -> bool:
    if any(k in title for k in ("推免", "保研", "推荐免试", "直博", "夏令营", "冬令营", "暑期学校")):
        return True
    if any(m in title for m in NON_BAOYAN_MARKERS + ("奖学金", "博士招生", "博士研究生", "申请考核", "申请-考核", "宿舍", "调剂")):
        return False
    return any(k in title + text[:400] for k in ("推免", "保研", "推荐免试", "夏令营", "冬令营", "直博", "优秀大学生开放日"))


def clean_text(text: str) -> str:
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def summarize(text: str, limit: int = 160) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    return flat[:limit] + ("…" if len(flat) > limit else "")


def parse_notice(title: str, text: str, links: list[dict], source: dict, published: str | None, url: str, overrides: dict | None = None) -> dict:
    text = clean_text(text)
    cfg = source.get("config") or {}
    disciplines = source.get("disciplines") or []
    ov = overrides or {}
    college = ov.get("college") or source.get("college") or ""
    if not college:
        # 从标题中识别学院（同一学校已接入的学院名）
        known = [r["college"] for r in db.q("SELECT DISTINCT college FROM sources WHERE school=? AND college<>''", (source.get("school", ""),))]
        for c in known:
            if c and c in title:
                college = c
                break
    category = guess_category(title)
    stage = stage_of(category, title)
    mapped = {"夏令营": "夏令营", "冬令营": "夏令营", "预推免": "预推免", "正式推免": "正式填报", "正式填报": "正式填报", "复试": "复试"}.get(ov.get("stage", ""))
    if mapped:
        stage = mapped
        category = mapped if mapped in ("夏令营", "预推免", "复试") else category
    start, end, note = extract_apply_window(text, published)
    entry = ""
    for lk in links:
        t = (lk.get("text") or "") + " " + lk.get("url", "")
        if lk.get("url") == url:
            continue
        if re.search(r"报名|申请|系统|入口|填报|register|apply|sign ?up", t, re.I):
            entry = lk["url"]
            break
    if not entry and "推免服务系统" in text:
        entry = NATIONAL_SYSTEM
    return {
        "title": title.strip(),
        "school": ov.get("school") or source.get("school", ""),
        "college": college,
        "program": guess_program(title, text, disciplines),
        "year": guess_year(title, text, published) or (int(ov["year"]) if str(ov.get("year", "")).isdigit() else None),
        "category": category,
        "stage": stage,
        "region": ov.get("region") or source.get("region", ""),
        "disciplines": disciplines,
        "published_at": published,
        "apply_start": start,
        "apply_end": end,
        "deadline_time_note": note,
        "conditions": extract_conditions(text),
        "materials": extract_materials(text),
        "entry_url": entry,
        "raw_text": text[:20000],
        "summary": summarize(text),
        "content_hash": hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest(),
        "relevant": is_baoyan_relevant(title, text),
    }


# ---------------------------------------------------------------- 入库


def notice_dict(row: dict) -> dict:
    out = dict(row)
    out["conditions"] = db.jloads(row.get("conditions"), [])
    out["materials"] = db.jloads(row.get("materials"), [])
    out["disciplines"] = db.jloads(row.get("disciplines"), [])
    out["favorite"] = bool(row.get("favorite"))
    out["is_aggregator"] = bool(row.get("is_aggregator"))
    out["in_list"] = bool(row.get("in_list"))
    out["relevant"] = bool(row.get("relevant", 1))
    return out


def _title_key(title: str) -> str:
    t = re.sub(r"^[\[【(（]?[^\]】)）]{0,12}[\]】)）]?", "", title)
    for w in CHANGE_WORDS:
        t = t.replace(w, "")
    t = re.sub(r"20\d{2}\s*年?", "", t)
    return re.sub(r"[\s：:，,。.、\-—_]+", "", t)


def _bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(max(0, len(s) - 1))}


def _similar(a: str, b: str) -> float:
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / min(len(A), len(B))


def find_superseded(parsed: dict, url: str) -> int | None:
    """延期/调整类公告 → 找到被它影响的原公告。"""
    title = parsed["title"]
    if not any(w in title for w in CHANGE_WORDS):
        return None
    key = _title_key(title)
    if len(key) < 6:
        return None
    rows = db.q(
        "SELECT id, title, url, apply_end FROM notices WHERE school=? AND duplicate_of IS NULL AND url<>? ORDER BY id ASC LIMIT 300",
        (parsed["school"], url),
    )
    best, best_s = None, 0.0
    for r in rows:
        s = _similar(key, _title_key(r["title"]))
        if s > best_s:  # 相似度相同时保留最早的一条（原公告）
            best, best_s = r, s
    return best["id"] if best and best_s >= 0.45 else None


_notice_lock = threading.Lock()


def upsert_notice(source: dict, item: dict, detail: dict | None, *, remote=False) -> tuple[int, str]:
    """返回 (notice_id, action)。action: new / updated / unchanged / duplicate。"""
    # 官网与研招网会同时发现同一条原文，查询和写入放在同一把锁里。
    with _notice_lock:
        return _upsert_notice(source, item, detail, remote)


def _upsert_notice(source, item, detail, remote):
    url = scraper.norm_url(item["url"])
    existing = db.q1("SELECT * FROM notices WHERE url=?", (url,))
    # 同一条原文先被聚合站发现时，后续让官网接管；反过来不覆盖官网正文。
    if existing and existing["source_id"] != source["id"]:
        # 研招网摘要仅用于发现。学校官网随后抓到正文时可以接管同一链接。
        from_index = (existing["source_id"] or "").startswith("desktop_chsi_")
        incoming_index = source["id"].startswith("desktop_chsi_")
        if source.get("kind") == "aggregator" or (not existing["is_aggregator"] and not from_index):
            return existing["id"], "unchanged"
        if incoming_index and existing["is_aggregator"]:
            # 聚合站链接得到研招网确认后可直接展示，保留已经提取的正文。
            db.execute("UPDATE notices SET source_id=?,is_aggregator=0,relevant=1 WHERE id=?", (source["id"], existing["id"]))
            return existing["id"], "updated"
        if incoming_index:
            return existing["id"], "unchanged"
        db.execute("UPDATE notices SET source_id=?, is_aggregator=0 WHERE id=?", (source["id"], existing["id"]))
    if (existing and source["id"].startswith("desktop_chsi_") and existing["raw_text"]
            and existing["raw_text"] != existing["title"]):
        return existing["id"], "unchanged"
    text = existing["raw_text"] if remote and existing else (detail or {}).get("text", "")
    published = item.get("date") or (detail or {}).get("date")
    overrides = {k: item[k] for k in ("school", "college", "stage", "region", "year") if item.get(k)}
    parsed = parse_notice(item["title"], text, (detail or {}).get("links", []), source, published, url, overrides)
    if source["id"] == "desktop_chsi_topic":
        parsed["relevant"] = True
    pdf_url = (detail or {}).get("pdf_url") or ""
    if pdf_url and len(text) < 200:
        parsed["body_note"] = f"正文为 PDF，请打开原文查看：{pdf_url}"
    elif len(text) < 40:
        parsed["body_note"] = "未能提取到正文，请打开原文查看"
    else:
        parsed["body_note"] = ""
    if remote:
        # 服务端只发摘要，本机已经抓到的正文、附件入口和提取结果继续保留。
        for key in ("apply_start", "apply_end", "program", "stage", "year"):
            if key in item:
                parsed[key] = item[key]
        parsed["relevant"] = True
        parsed["content_hash"] = hashlib.sha256(db.jdumps(item).encode()).hexdigest()
        if existing:
            for key in ("entry_url", "summary", "body_note", "deadline_time_note"):
                parsed[key] = existing[key]
            for key in ("materials", "conditions", "disciplines"):
                parsed[key] = db.jloads(existing[key], [])
    now = db.now_iso()
    if existing:
        if existing["source_id"] == source["id"] and parsed["content_hash"] == existing.get("content_hash") and item["title"] == existing["title"]:
            db.execute("UPDATE notices SET in_list=1, fetched_at=?, link_status='ok' WHERE id=?", (now, existing["id"]))
            return existing["id"], "unchanged"
        changes = {}
        for f in ("apply_start", "apply_end", "deadline_time_note", "title"):
            if existing.get(f) != parsed.get(f):
                changes[f] = [existing.get(f), parsed.get(f)]
        db.execute(
            """UPDATE notices SET title=?, school=?, college=?, program=?, year=?, category=?, stage=?, region=?, disciplines=?,
               published_at=COALESCE(?, published_at), apply_start=?, apply_end=?, deadline_time_note=?, conditions=?, materials=?,
               entry_url=?, raw_text=?, summary=?, content_hash=?, fetched_at=?, link_status='ok', in_list=1, change_flag=?, body_note=?, relevant=?
               WHERE id=?""",
            (
                parsed["title"], parsed["school"], parsed["college"], parsed["program"], parsed["year"], parsed["category"], parsed["stage"],
                parsed["region"], db.jdumps(parsed["disciplines"]), parsed["published_at"], parsed["apply_start"], parsed["apply_end"],
                parsed["deadline_time_note"], db.jdumps(parsed["conditions"]), db.jdumps(parsed["materials"]), parsed["entry_url"],
                parsed["raw_text"], parsed["summary"], parsed["content_hash"], now,
                "改期" if "apply_end" in changes else ("变更" if changes else ""), parsed["body_note"], int(parsed["relevant"]), existing["id"],
            ),
        )
        db.execute(
            "INSERT INTO notice_revisions(notice_id, fetched_at, content_hash, title, diff, changes) VALUES(?,?,?,?,?,?)",
            (existing["id"], now, parsed["content_hash"], parsed["title"], "官方原文内容发生变化", db.jdumps(changes)),
        )
        return existing["id"], "updated"

    dup = db.q1(
        "SELECT id FROM notices WHERE school=? AND title=? AND (published_at=? OR published_at IS NULL OR ? IS NULL) LIMIT 1",
        (parsed["school"], parsed["title"], parsed["published_at"], parsed["published_at"]),
    )
    supersedes = find_superseded(parsed, url)
    nid = db.execute(
        """INSERT INTO notices(source_id, url, title, school, college, program, year, category, stage, region, disciplines,
           published_at, apply_start, apply_end, deadline_time_note, conditions, materials, entry_url, raw_text, summary,
           content_hash, fetched_at, is_aggregator, duplicate_of, supersedes_id, change_flag, body_note, relevant)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            source["id"], url, parsed["title"], parsed["school"], parsed["college"], parsed["program"], parsed["year"], parsed["category"],
            parsed["stage"], parsed["region"], db.jdumps(parsed["disciplines"]), parsed["published_at"], parsed["apply_start"],
            parsed["apply_end"], parsed["deadline_time_note"], db.jdumps(parsed["conditions"]), db.jdumps(parsed["materials"]),
            parsed["entry_url"], parsed["raw_text"], parsed["summary"], parsed["content_hash"], now,
            1 if source.get("kind") == "aggregator" else 0, dup["id"] if dup else None, supersedes,
            "延期" if supersedes else "", parsed["body_note"], int(parsed["relevant"]),
        ),
    )
    return nid, ("duplicate" if dup else "new")


def refresh_source(source: dict, max_details: int = 12) -> dict:
    """增量刷新一个数据源。返回统计。"""
    started = db.now_iso()
    stats = {"source_id": source["id"], "list_items": 0, "new": 0, "updated": 0, "unchanged": 0, "duplicate": 0, "failed": 0, "error": ""}
    try:
        key = "notice_cursor_" + source["id"]
        res = scraper.fetch_list(dict(source, cursor=db.get_setting(key, {})))
        if res.get("not_modified"):
            db.execute("UPDATE sources SET last_checked_at=?, last_status='ok', last_error='' WHERE id=?", (started, source["id"]))
            stats["not_modified"] = True
            return stats
        items = res["items"]
        stats["list_items"] = len(items)
        stats["pages"] = res.get("pages", 1)
        known = {r["url"]: r for r in db.q("SELECT url, title, content_hash, link_status, raw_text=title AS stub, relevant, published_at FROM notices WHERE source_id=? ORDER BY fetched_at ASC", (source["id"],))}
        # 报名截止时间可能只改正文。每个官网每轮最多复查一条六小时前抓过的相关公告。
        revisit = None
        if source.get("desktop") and source.get("kind") != "aggregator":
            revisit = db.q1("""SELECT url,title,published_at AS date FROM notices
                               WHERE source_id=? AND relevant=1 AND raw_text<>title
                               AND link_status='ok' AND julianday(fetched_at)<=julianday('now','-6 hours')
                               AND (published_at IS NULL OR published_at>=date('now','-180 days'))
                               ORDER BY fetched_at LIMIT 1""", (source["id"],))
        urls = [it["url"] for it in items]
        current = set(urls)
        # 上一轮只存过标题的通知，即使已经翻到更早的页也要继续补正文。
        if source.get("kind") != "aggregator":
            items.extend(dict(url=u, title=k["title"], date=k["published_at"]) for u, k in known.items()
                         if u not in current and k["relevant"] and k["stub"] and scraper.fetchable(u))
        if source.get("kind") == "aggregator":
            # 聚合站只提供线索，跳过已由官网管理的链接。
            official = {r["url"] for r in db.q("SELECT url FROM notices WHERE is_aggregator=0")}
            items = [it for it in items if it["url"] not in official]
        # 正文请求有限，先给明确的推免通知，再处理普通公告。
        items.sort(key=lambda it: (not is_baoyan_relevant(it["title"]), known.get(it["url"], {}).get("link_status") == "失效"))
        if revisit and scraper.fetchable(revisit["url"]):
            current_item = next((it for it in items if it["url"] == revisit["url"]), None)
            if current_item:
                items.remove(current_item)
            items.insert(0, current_item or revisit)
        fetched = 0
        for it in items:
            k = known.get(it["url"])
            need_detail = ((revisit and it["url"] == revisit["url"]) or k is None or k["title"] != it["title"] or not k.get("content_hash")
                           or k["link_status"] == "失效" or k["stub"])
            if need_detail and fetched >= max_details:
                if k is None:
                    _, action = upsert_notice(source, it, {"text": it["title"], "links": []})
                    stats[action] += 1
                continue
            if not need_detail:
                if k["relevant"] and not is_baoyan_relevant(k["title"]):
                    row = db.q1("SELECT raw_text FROM notices WHERE url=?", (it["url"],))
                    if not is_baoyan_relevant(k["title"], row["raw_text"] or ""):
                        db.execute("UPDATE notices SET relevant=0 WHERE url=?", (it["url"],))
                stats["unchanged"] += 1
                continue
            if not scraper.fetchable(it["url"]):
                # PDF、外链公众号等：只保存标题与链接
                if k is None:
                    upsert_notice(source, it, {"text": it["title"], "links": [], "pdf_url": it["url"] if it["url"].lower().endswith(".pdf") else ""})
                    stats["new"] += 1
                continue
            fetched += 1
            try:
                detail = scraper.fetch_detail(it["url"], source.get("config") or {})
            except scraper.FetchError as e:
                stats["failed"] += 1
                if k is None:
                    upsert_notice(source, it, {"text": it["title"], "links": []})
                    db.execute("UPDATE notices SET link_status='失效' WHERE url=?", (it["url"],))
                else:
                    db.execute("UPDATE notices SET link_status='失效' WHERE url=?", (it["url"],))
                _ = e
                continue
            _, action = upsert_notice(source, it, detail)
            stats[action] = stats.get(action, 0) + 1
        # 每次只扫描部分历史页，只更新本轮确实看到的记录。
        if urls:
            for offset in range(0, len(urls), 500):
                batch = urls[offset:offset + 500]
                marks = ",".join("?" for _ in batch)
                db.execute(f"UPDATE notices SET in_list=1 WHERE source_id=? AND url IN ({marks})", [source["id"], *batch])
        db.set_setting(key, res.get("cursor", {}))
        if res.get("error"):
            raise scraper.FetchError(res["error"])
        if stats["failed"]:
            raise scraper.FetchError(f'{stats["failed"]} 条正文抓取失败，后续刷新重试')
        db.execute(
            "UPDATE sources SET last_checked_at=?, last_success_at=?, last_status='ok', last_error='', etag=?, last_modified=?, item_count=? WHERE id=?",
            (started, db.now_iso(), res.get("etag"), res.get("last_modified"), len(items), source["id"]),
        )
    except Exception as e:  # noqa: BLE001
        stats["error"] = f"{type(e).__name__}: {e}"
        db.execute("UPDATE sources SET last_checked_at=?, last_status='error', last_error=? WHERE id=?", (started, stats["error"][:500], source["id"]))
    return stats


_refresh_workers = ThreadPoolExecutor(max_workers=5, thread_name_prefix="notice")


def refresh_desktop(only_enabled=True, source_ids=None, max_details=12) -> dict:
    """学生端整轮刷新可用服务器，单独选中的栏目仍直接访问原站。"""
    import os
    from .notice_feed import pull

    server = os.getenv("BYQ_NOTICE_SERVER", "").strip().rstrip("/")
    if server and not source_ids:
        return pull(server)
    return refresh_all(only_enabled, source_ids, max_details, desktop=True)


def refresh_all(only_enabled: bool = True, source_ids: list[str] | None = None, max_details: int = 12, *, desktop=False) -> dict:
    sql = "SELECT * FROM sources WHERE 1=1"
    params: list[Any] = []
    if only_enabled:
        sql += " AND enabled=1"
    if source_ids:
        sql += f" AND id IN ({','.join('?' for _ in source_ids)})"
        params.extend(source_ids)
    rows = db.q(sql, params)
    # 不同站点并行，校内多个栏目按域名分组。聚合入口最后执行，官网优先入库。
    from urllib.parse import urlsplit
    groups = {}
    aggregators = []
    for row in rows:
        source = source_dict(row)
        source["desktop"] = desktop
        if source["kind"] == "aggregator":
            aggregators.append(source)
        else:
            groups.setdefault(urlsplit(source["list_url"]).hostname, []).append(source)

    def refresh_group(group):
        return [refresh_source(s, max_details) for s in group]

    results = [result for batch in _refresh_workers.map(refresh_group, groups.values()) for result in batch]
    results.extend(refresh_group(aggregators))
    if not source_ids:
        db.set_setting("notices_last_refresh", db.now_iso())
    return {
        "sources": len(results),
        "new": sum(r.get("new", 0) for r in results),
        "updated": sum(r.get("updated", 0) for r in results),
        "failed_sources": [r["source_id"] for r in results if r.get("error")],
        "results": results,
        "finished_at": db.now_iso(),
    }


# ---------------------------------------------------------------- 查询


def today() -> str:
    return time.strftime("%Y-%m-%d")


def apply_status(n: dict) -> str:
    t = today()
    start, end = n.get("apply_start"), n.get("apply_end")
    if not end and not start:
        return "未注明"
    if end and end < t:
        return "已截止"
    if start and start > t:
        return "未开始"
    return "报名中"


def search(filters: dict) -> dict:
    sql = "SELECT * FROM notices WHERE duplicate_of IS NULL"
    params: list[Any] = []
    kw = (filters.get("q") or "").strip()
    if kw:
        sql += " AND (title LIKE ? OR school LIKE ? OR college LIKE ? OR program LIKE ? OR raw_text LIKE ?)"
        like = f"%{kw}%"
        params += [like] * 5
    if filters.get("region"):
        sql += " AND region=?"
        params.append(filters["region"])
    if filters.get("school"):
        sql += " AND school=?"
        params.append(filters["school"])
    if filters.get("discipline"):
        sql += " AND (program=? OR disciplines LIKE ? OR title LIKE ?)"
        params += [filters["discipline"], f'%"{filters["discipline"]}"%', f"%{filters['discipline']}%"]
    if filters.get("stage"):
        sql += " AND stage=?"
        params.append(filters["stage"])
    if filters.get("category"):
        sql += " AND category=?"
        params.append(filters["category"])
    if filters.get("year"):
        sql += " AND year=?"
        params.append(int(filters["year"]))
    if filters.get("favorite"):
        sql += " AND favorite=1"
    if filters.get("include_aggregator") in (None, False, "0", 0):
        sql += " AND is_aggregator=0"
    if filters.get("relevant_only", True):
        sql += " AND relevant=1"
    # 先筛选，再计数和分页，避免后面的匹配记录被漏掉。
    t = today()
    if filters.get("status"):
        sql += """ AND CASE WHEN COALESCE(apply_end,'')='' AND COALESCE(apply_start,'')='' THEN '未注明'
                  WHEN apply_end<>'' AND apply_end<? THEN '已截止'
                  WHEN apply_start>? THEN '未开始' ELSE '报名中' END=?"""
        params.extend([t, t, filters["status"]])
    if filters.get("soon"):
        sql += " AND julianday(apply_end)-julianday(?) BETWEEN 0 AND ?"
        params.extend([t, int(filters["soon"])])
    if filters.get("changed"):
        sql += " AND (change_flag<>'' OR supersedes_id IS NOT NULL)"
    total = db.q1(sql.replace("SELECT *", "SELECT COUNT(*) AS n", 1), params)["n"]
    per_page = min(100, max(1, int(filters.get("per_page") or 30)))
    page = min(max(1, (total + per_page - 1) // per_page), max(1, int(filters.get("page") or 1)))
    sql = sql.replace("SELECT *", "SELECT *, julianday(apply_end)-julianday(?) AS days_left", 1)
    sql += " ORDER BY COALESCE(apply_end, published_at, '') DESC, id DESC LIMIT ? OFFSET ?"
    out = [notice_dict(r) for r in db.q(sql, [t, *params, per_page, (page - 1) * per_page])]
    for n in out:
        n["apply_status"] = apply_status(n)
    return {"items": out, "total": total, "page": page, "per_page": per_page}


def impacted(notice_id: int) -> dict:
    """官方改期/延期后，受影响的申请与提醒。"""
    n = db.q1("SELECT * FROM notices WHERE id=?", (notice_id,))
    if not n:
        return {"applications": [], "events": [], "notices": []}
    ids = [notice_id]
    if n.get("supersedes_id"):
        ids.append(n["supersedes_id"])
    marks = ",".join("?" for _ in ids)
    revs = db.q(f"SELECT * FROM notice_revisions WHERE notice_id IN ({marks}) ORDER BY id DESC LIMIT 5", ids)
    apps = db.q(
        f"""SELECT a.id, a.batch, a.deadline, a.status, p.name AS program_name, c.name AS college_name, s.name AS school_name
            FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
            WHERE a.notice_id IN ({marks})""",
        ids,
    )
    events = db.q(
        f"""SELECT e.* FROM events e WHERE e.notice_id IN ({marks})
            OR e.application_id IN (SELECT id FROM applications WHERE notice_id IN ({marks}))""",
        ids * 2,
    )
    for a in apps:
        a["new_deadline"] = n.get("apply_end")
        a["deadline_changed"] = bool(n.get("apply_end") and a.get("deadline") != n.get("apply_end"))
    for e in events:
        will_move = e["kind"] in ("报名截止", "提交材料", "待录取确认") or "截止" in e["title"]
        e["will_sync"] = bool(will_move and n.get("apply_end"))
        e["new_starts_at"] = (n.get("apply_end") or "") + ("T23:59" if n.get("apply_end") else "") if will_move else ""
    return {"notice": notice_dict(n), "revisions": revs, "applications": apps, "events": events}


def changes_overview() -> list[dict]:
    rows = db.q(
        "SELECT * FROM notices WHERE (change_flag<>'' OR supersedes_id IS NOT NULL) AND duplicate_of IS NULL ORDER BY id DESC LIMIT 50"
    )
    out = []
    for r in rows:
        imp = impacted(r["id"])
        if imp["applications"] or imp["events"] or r.get("supersedes_id"):
            out.append(
                {
                    "notice": notice_dict(r),
                    "applications": imp["applications"],
                    "events": imp["events"],
                    "revisions": imp["revisions"],
                }
            )
    return out


def apply_change(notice_id: int) -> dict:
    """把官方的新截止时间同步到关联的申请与日程。"""
    imp = impacted(notice_id)
    n = imp["notice"]
    new_end = n.get("apply_end")
    if not new_end:
        return {"ok": False, "error": "该通知没有可同步的截止日期"}
    stamp = new_end + "T23:59"
    n_apps = n_events = 0
    for a in imp["applications"]:
        db.execute("UPDATE applications SET deadline=?, updated_at=? WHERE id=?", (new_end, db.now_iso(), a["id"]))
        n_apps += 1
    for e in imp["events"]:
        if e["kind"] in ("报名截止", "提交材料", "待录取确认") or "截止" in e["title"]:
            db.execute("UPDATE events SET starts_at=?, updated_at=?, note=? WHERE id=?", (stamp, db.now_iso(), "已按官方改期同步", e["id"]))
            n_events += 1
    return {"ok": True, "applications": n_apps, "events": n_events, "deadline": new_end}

"""条件解析与比对。

- parse_rules(): 从官网原文中的一句话里提取可机器比对的硬性条件（排名、英语、绩点、专业）。
- compare(): 用学生档案逐条比对，区分“官网明文条件”与“缺少证据/待核实”。
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
import re
from typing import Any

from .notices import DISCIPLINES

RELATED_MAJORS = [
    {"计算机科学与技术", "软件工程", "人工智能", "数据科学", "大数据", "网络空间安全", "信息安全", "电子信息", "计算机技术"},
    {"电子信息", "通信工程", "集成电路", "微电子", "电气工程", "自动化", "控制科学与工程", "仪器科学", "光学工程"},
    {"数学", "统计", "数据科学", "大数据", "人工智能"},
    {"机械工程", "车辆工程", "航空航天", "工业工程", "材料科学"},
]


def profile_rank_percent(profile: dict) -> float | None:
    try:
        r = float(profile.get("rank") or 0)
        t = float(profile.get("rank_total") or 0)
        if r > 0 and t > 0:
            return r / t * 100
        p = float(profile.get("rank_percent") or 0)
        return p if p > 0 else None
    except Exception:
        return None


def _num(s: str | None) -> float | None:
    try:
        return float(s) if s not in (None, "") else None
    except Exception:
        return None


@lru_cache(maxsize=1)
def _universities():
    data = Path(__file__).resolve().parents[1] / "data"
    official = json.loads((data / "double_first.json").read_text(encoding="utf8"))
    schools = json.loads((data / "universities.json").read_text(encoding="utf8"))
    return set(official["schools"]), {s["school"] for s in schools}, official["source"]


def _origin_rule(text):
    # 分句检查，学校自我介绍、优先条件和并列替代路径不作硬门槛。
    for sentence in re.split(r"[。；;\n]", text):
        clause = re.sub(r'[\s“”「」"]', '', sentence)
        if "双一流" not in clause or re.search("不要求|不限|不限制|非双一流|不局限|不强制",clause):
            continue
        if not re.search(r"(?:须|应为|需为|仅限|只限|仅招|要求|来自|就读于|本科院校|本科就读|毕业于).{0,16}双一流|双一流(?:建设)?(?:高校|大学|院校).{0,12}(?:应届|本科生|学生|推免生|优先)",clause):
            continue
        if re.search("优先|鼓励|建议|原则上|一般|学科|专业建设|或|例外|放宽|破格|之一",clause):
            return "origin_review"
        return "double_first"
    return None


def parse_rules(text: str) -> list[dict]:
    rules: list[dict] = []

    def add(kind: str, required: Any, label: str) -> None:
        if not any(r["type"] == kind and r["required"] == required for r in rules):
            rules.append({"type": kind, "required": required, "text": text.strip(), "label": label})

    origin = _origin_rule(text)
    if origin:
        add(origin, True, "本科院校为双一流建设高校" if origin=="double_first" else "核对本科院校或学科的适用条件")
    if origin == "origin_review":
        return rules
    m = re.search(r"前\s*(\d+(?:\.\d+)?)\s*%", text)
    if m:
        add("rank_percent", float(m.group(1)), f"专业排名前 {m.group(1)}%")
    m = re.search(r"排名[^。；，]{0,10}?前?\s*(\d+)\s*名", text)
    if m and not any(r["type"]=="rank_percent" for r in rules):
        add("rank", int(m.group(1)), f"专业排名前 {m.group(1)} 名")
    m = re.search(r"(?:英语)?四级[^。；，]{0,10}?(\d{3,4})\s*分?", text) or re.search(r"CET-?4[^0-9]{0,8}(\d{3,4})", text, re.I)
    if m:
        add("cet4", int(m.group(1)), f"英语四级 ≥ {m.group(1)}")
    elif "四级" in text or re.search(r"CET-?4", text, re.I):
        add("cet4", 425, "英语四级通过")
    m = re.search(r"(?:英语)?六级[^。；，]{0,10}?(\d{3,4})\s*分?", text) or re.search(r"CET-?6[^0-9]{0,8}(\d{3,4})", text, re.I)
    if m:
        add("cet6", int(m.group(1)), f"英语六级 ≥ {m.group(1)}")
    elif "六级" in text or re.search(r"CET-?6", text, re.I):
        add("cet6", 425, "英语六级通过")
    m = re.search(r"雅思[^0-9]{0,6}(\d(?:\.\d)?)", text)
    if m:
        add("ielts", float(m.group(1)), f"雅思 ≥ {m.group(1)}")
    m = re.search(r"托福[^0-9]{0,6}(\d{2,3})", text)
    if m:
        add("toefl", int(m.group(1)), f"托福 ≥ {m.group(1)}")
    m = re.search(r"(?:GPA|绩点|平均学分绩)[^0-9]{0,8}(\d(?:\.\d)?)", text, re.I)
    if m:
        add("gpa", float(m.group(1)), f"绩点 ≥ {m.group(1)}")
    if "专业" in text:
        kws = [d for d in DISCIPLINES if d in text]
        if kws:
            add("major", kws, "专业背景：" + " / ".join(kws))
    if "应届" in text or "学士" in text:
        add("degree", "应届本科", "应届本科毕业生")
    return rules


def _major_ok(major: str, kws: list[str]) -> bool | None:
    if not major:
        return None
    for k in kws:
        if k in major or major in k:
            return True
    for group in RELATED_MAJORS:
        if any(k in major or major in k for k in group) and any(k in group for k in kws):
            return True
    return False


def evaluate_rule(rule: dict, profile: dict) -> dict:
    t, req = rule["type"], rule["required"]
    actual: Any = None
    met: bool | None = None
    if t in ("double_first", "origin_review"):
        actual = (profile.get("undergrad_school") or "").strip() or None
        listed, schools, source = _universities()
        if t == "double_first" and actual:
            normalized = actual.replace("(", "（").replace(")", "）")
            if normalized in listed:
                met = True
            elif normalized in schools and normalized not in {"上海体育大学", "中国地质大学", "中国石油大学"}:
                met = False
        return dict(type=t, requirement=rule["label"], text=rule["text"], your_value=actual,
                    met=met, reference=source, reference_title="教育部第二轮双一流建设高校名单")
    if t == "rank_percent":
        actual = profile_rank_percent(profile)
        met = None if actual is None else actual <= float(req)
        actual = None if actual is None else f"{actual:.1f}%"
    elif t == "rank":
        actual = _num(profile.get("rank"))
        met = None if not actual else actual <= float(req)
        actual = None if not actual else f"第 {int(actual)} 名"
    elif t in ("cet4", "cet6", "ielts", "toefl", "gpa"):
        actual = _num(profile.get(t))
        met = None if actual is None else actual >= float(req)
    elif t == "major":
        actual = profile.get("major") or None
        met = _major_ok(profile.get("major", ""), req)
    elif t == "degree":
        q = profile.get("qualification", "")
        actual = q or None
        met = None if not q else q != "无"
    return {"type": t, "requirement": rule["label"], "text": rule["text"], "your_value": actual, "met": met}


def compare(profile: dict, notice: dict, verified: bool = False) -> dict:
    """返回 {hard_conditions, missing_evidence, status, summary}。"""
    conditions = notice.get("conditions") or []
    conditions = [conditions] if isinstance(conditions,str) else list(conditions)
    for sentence in re.split(r"[。；;\n]", notice.get("raw_text") or ""):
        if _origin_rule(sentence) and sentence not in conditions:
            conditions.append(sentence)
    seen: set[tuple] = set()
    hard: list[dict] = []
    for c in conditions:
        for rule in parse_rules(c):
            key = (rule["type"], str(rule["required"]))
            if key in seen:
                continue
            seen.add(key)
            ev = evaluate_rule(rule, profile)
            ev.update(
                {
                    "kind": "官网明文",
                    "source_url": notice.get("url", ""),
                    "source_title": notice.get("title", ""),
                    "source_date": notice.get("published_at") or "官网未注明",
                    "source_year": notice.get("year"),
                    "verified_live": bool(verified),
                }
            )
            hard.append(ev)
    missing = []
    for h in hard:
        if h["met"] is False:
            missing.append(f"不满足：{h['requirement']}（你的情况：{h['your_value'] or '未填写'}）")
        elif h["type"] == "origin_review":
            missing.append("院校偏好或替代条件需按该批次原文核对")
        elif h["type"] == "double_first" and h["met"] is None:
            missing.append("请核对本科院校全称及教育部双一流名单")
        elif h["met"] is None:
            missing.append(f"缺少证据：档案中未填写「{h['requirement']}」对应的成绩或信息")
    if not hard:
        status = "待核实"
        missing.append("官网通知正文未提取到明确的申请条件，需人工核对原文")
    elif verified and any(h["met"] is False for h in hard):
        status = "不满足硬性条件"
    elif any(h["met"] is None for h in hard) or not verified:
        status = "待核实"
    else:
        status = "符合硬性条件"
    met_n = sum(1 for h in hard if h["met"] is True)
    summary = f"共 {len(hard)} 条硬性条件，满足 {met_n} 条" + (f"，待补充 {len(hard) - met_n} 条" if len(hard) - met_n else "")
    return {"hard_conditions": hard, "missing_evidence": missing, "status": status, "summary": summary, "has_conditions": bool(conditions)}


def band_for_grade(profile: dict) -> str:
    p = profile_rank_percent(profile)
    if p is None:
        return "未填写"
    if p <= 5:
        return "前5%"
    if p <= 10:
        return "前10%"
    if p <= 20:
        return "前20%"
    if p <= 50:
        return "前50%"
    return "其他"


def band_for_english(profile: dict) -> str:
    if _num(profile.get("cet6")):
        return "六级"
    if _num(profile.get("cet4")):
        return "四级"
    if _num(profile.get("ielts")) or _num(profile.get("toefl")):
        return "雅思/托福"
    return "未填写"


def _unused() -> None:
    _ = math

"""从材料文本中提取档案字段（规则 + 正则），每条结果带出处，可人工纠错。"""
from __future__ import annotations

import re
from typing import Any

from .. import db
from .notices import PROVINCES

FIELD_LABELS = {
    "name": "姓名",
    "undergrad_school": "本科院校",
    "undergrad_college": "本科院系",
    "major": "本科专业",
    "grade": "年级",
    "grad_year": "毕业届别",
    "qualification": "推免资格",
    "rank": "成绩排名",
    "rank_total": "排名分母",
    "gpa": "绩点 / GPA",
    "cet4": "英语四级",
    "cet6": "英语六级",
    "ielts": "雅思",
    "toefl": "托福",
    "research": "科研经历",
    "competitions": "竞赛获奖",
    "interests": "兴趣方向",
    "region_pref": "地域偏好",
    "advisor": "意向导师",
    "email": "邮箱",
    "phone": "手机",
    "notes": "备注",
}
QUALIFICATION_OPTIONS = ["已确定具备", "预计具备", "尚不确定", "无"]
REGION_OPTIONS = PROVINCES

LINE_PATTERNS: dict[str, list[re.Pattern]] = {
    "name": [re.compile(r"姓\s*名[:：]\s*([\u4e00-\u9fa5·]{2,8})")],
    "undergrad_school": [re.compile(r"(?:本科院校|所在学校|学校|院校)[:：]\s*([^\s，,。；;]{2,24})"), re.compile(r"([\u4e00-\u9fa5]{2,14}(?:大学|学院))")],
    "major": [re.compile(r"(?:本科专业|所学专业|就读专业|专业名称|专\s*业)[:：]\s*([^\s，,。；;（）()]{2,24})")],
    "grade": [re.compile(r"(?:年\s*级)[:：]\s*(20\d{2}\s*级)")],
    "grad_year": [re.compile(r"(20\d{2})\s*届")],
    "rank": [re.compile(r"(?:专业排名|成绩排名|排\s*名|位\s*次)[:：]?\s*第?\s*(\d{1,4})\s*(?:名|位)?\s*[/／]\s*\d{1,5}"), re.compile(r"(?:专业排名|成绩排名|排\s*名|位\s*次)[:：]?\s*第?\s*(\d{1,4})\s*(?:名|位)")],
    "rank_total": [re.compile(r"(?:专业排名|成绩排名|排\s*名|位\s*次)[^/\n]{0,12}[/／]\s*(\d{1,5})"), re.compile(r"(?:专业人数|班级人数|年级人数|总人数)[:：]?\s*(\d{1,5})")],
    "gpa": [re.compile(r"(?:GPA|绩点|平均学分绩点?|平均绩点)[^0-9\n]{0,6}(\d\.\d{1,2})", re.I)],
    "cet4": [re.compile(r"(?:英语)?四级[^0-9\n]{0,8}(\d{3,4})"), re.compile(r"CET-?4[^0-9\n]{0,6}(\d{3,4})", re.I)],
    "cet6": [re.compile(r"(?:英语)?六级[^0-9\n]{0,8}(\d{3,4})"), re.compile(r"CET-?6[^0-9\n]{0,6}(\d{3,4})", re.I)],
    "ielts": [re.compile(r"雅思[^0-9\n]{0,6}(\d(?:\.\d)?)")],
    "toefl": [re.compile(r"托福[^0-9\n]{0,6}(\d{2,3})")],
    "email": [re.compile(r"([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})")],
    "phone": [re.compile(r"(?:手机|电话|联系方式)[:：]?\s*(1[3-9]\d{9})")],
    "advisor": [re.compile(r"(?:意向导师|导师)[:：]\s*([\u4e00-\u9fa5·]{2,8})")],
}
RESEARCH_KW = ("科研", "论文", "课题", "实验室", "项目", "SCI", "EI", "专利", "大创", "创新训练", "学术")
COMP_KW = ("竞赛", "挑战杯", "数学建模", "ACM", "蓝桥杯", "电子设计", "获奖", "一等奖", "二等奖", "三等奖", "金奖", "银奖", "铜奖", "国奖", "省奖")
INTEREST_KW = ("兴趣", "方向", "意向", "希望从事", "感兴趣", "研究兴趣")
REGION_KW = ("意向地区", "地区", "地域", "城市", "希望去", "偏好", "意向城市")


def _lines_with_location(version: dict) -> list[dict]:
    """把材料文本拆成行，并根据 text_meta 里的页面偏移标出每一行所在的页。"""
    meta = db.jloads(version.get("text_meta"), {}) or {}
    pages = [p for p in (meta.get("pages") or []) if isinstance(p, dict) and "start" in p]
    text = version.get("text_content") or ""
    out: list[dict] = []
    pos = 0
    for ln in text.split("\n"):
        stripped = ln.strip()
        if stripped:
            page = next((p["index"] for p in pages if p.get("start", 0) <= pos < p.get("end", 0)), None)
            out.append({"text": stripped, "location": f"第 {page} 页" if page else ""})
        pos += len(ln) + 1
    return out


def extract_from_versions(version_ids: list[int]) -> list[dict]:
    """返回 [{key, value, excerpt, location, version_id, material_id, confidence}]。"""
    results: dict[str, dict] = {}
    for vid in version_ids:
        v = db.q1(
            "SELECT v.*, m.name AS material_name FROM material_versions v JOIN materials m ON m.id=v.material_id WHERE v.id=?",
            (vid,),
        )
        if not v:
            continue
        lines = _lines_with_location(v)
        for ln in lines:
            text = ln["text"]
            for key, pats in LINE_PATTERNS.items():
                if key in results:
                    continue
                for pat in pats:
                    m = pat.search(text)
                    if m:
                        value = m.group(1).strip()
                        if key == "undergrad_school" and pat.pattern.startswith("([") and not text.startswith(("本科院校", "学校", "院校", "所在")):
                            # 泛化的“XX大学”匹配：只在文首几行且含“大学/学院”全称时采信
                            if ln is not lines[0] and "大学" not in value:
                                continue
                        results[key] = {
                            "key": key,
                            "value": value,
                            "excerpt": text[:160],
                            "location": ln["location"],
                            "version_id": vid,
                            "material_id": v["material_id"],
                            "material_name": v.get("material_name", ""),
                            "confidence": 0.85 if pat is pats[0] else 0.6,
                        }
                        break
            if "research" not in results and any(k in text for k in RESEARCH_KW) and 8 <= len(text) <= 200:
                results["research"] = {"key": "research", "value": text, "excerpt": text[:160], "location": ln["location"], "version_id": vid, "material_id": v["material_id"], "material_name": v.get("material_name", ""), "confidence": 0.5}
            if "competitions" not in results and any(k in text for k in COMP_KW) and 6 <= len(text) <= 200:
                results["competitions"] = {"key": "competitions", "value": text, "excerpt": text[:160], "location": ln["location"], "version_id": vid, "material_id": v["material_id"], "material_name": v.get("material_name", ""), "confidence": 0.5}
            if "interests" not in results and any(k in text for k in INTEREST_KW) and 4 <= len(text) <= 120:
                val = re.sub(r"^(兴趣方向|研究方向|意向方向|兴趣|方向|意向)[:：]\s*", "", text)
                results["interests"] = {"key": "interests", "value": val, "excerpt": text[:160], "location": ln["location"], "version_id": vid, "material_id": v["material_id"], "material_name": v.get("material_name", ""), "confidence": 0.5}
            if "region_pref" not in results and any(k in text for k in REGION_KW):
                provs = [p for p in PROVINCES if p in text]
                if provs:
                    results["region_pref"] = {"key": "region_pref", "value": "、".join(provs[:6]), "excerpt": text[:160], "location": ln["location"], "version_id": vid, "material_id": v["material_id"], "material_name": v.get("material_name", ""), "confidence": 0.6}
    # 百分比排名 → 换算
    if "rank" not in results:
        for vid in version_ids:
            v = db.q1("SELECT * FROM material_versions WHERE id=?", (vid,))
            if not v:
                continue
            m = re.search(r"前\s*(\d+(?:\.\d+)?)\s*%", v.get("text_content", ""))
            if m:
                results["rank_percent"] = {"key": "rank_percent", "value": m.group(1), "excerpt": m.group(0), "location": "", "version_id": vid, "material_id": v["material_id"], "material_name": "", "confidence": 0.6}
                break
    return list(results.values())


def profile() -> dict:
    rows = db.q("SELECT * FROM profile_fields")
    return {r["key"]: r["value"] for r in rows}


def profile_detail() -> list[dict]:
    rows = db.q("SELECT * FROM profile_fields ORDER BY key")
    out = []
    for r in rows:
        r["label"] = FIELD_LABELS.get(r["key"], r["key"])
        out.append(r)
    return out


def set_field(key: str, value: str, source: str = "manual", version_id: int | None = None, excerpt: str = "", location: str = "", confidence: float | None = None) -> None:
    db.execute(
        """INSERT INTO profile_fields(key, value, source, source_version_id, source_excerpt, source_location, confidence, updated_at)
           VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value, source=excluded.source, source_version_id=excluded.source_version_id,
             source_excerpt=excluded.source_excerpt, source_location=excluded.source_location, confidence=excluded.confidence, updated_at=excluded.updated_at""",
        (key, value, source, version_id, excerpt, location, confidence, db.now_iso()),
    )


def is_profile_started() -> bool:
    row = db.q1("SELECT COUNT(*) AS n FROM profile_fields WHERE value<>''")
    return bool(row and row["n"] > 0)


def _unused() -> Any:
    return FIELD_LABELS

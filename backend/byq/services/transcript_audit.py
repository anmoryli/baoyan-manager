"""只核对成绩单里明确标出的全表汇总，所有计算都留在本机。"""
from decimal import Decimal, ROUND_HALF_UP
import re
import unicodedata


# 毕业要求可能紧挨着实得学分，保留它的列位，取值时跳过。
_FIELDS = {
    "要求": r"毕业(?:应取得|要求|所需|应修)(?:总)?学分|应修总学分",
    "学分": r"(?:已获得|实得|已修|总计|累计获得|累计已修|累计)(?:总)?学分(?:数)?|总学分(?:数)?|total credits(?: earned)?",
    "加权均分": r"加权平均(?:成绩|分)|加权均分|weighted average",
    "平均成绩": r"(?:历年|累计|总)?平均(?:成绩|分)|average score",
    "平均绩点": r"(?:历年|累计|总)?平均(?:学分)?绩点|(?:累计|总)GPA|cumulative GPA|CGPA",
}
_LABEL = re.compile("|".join(f"(?P<{key}>{value})" for key, value in _FIELDS.items()), re.I)
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _summaries(lines):
    """支持同一行的键值对，以及表头下一行集中列出的数字。"""
    lines = [unicodedata.normalize("NFKC", s).strip() for s in lines if s.strip()]
    for index, line in enumerate(lines):
        if re.search("学期|学年|本期|本页|semester|term", line, re.I):
            continue
        labels = list(_LABEL.finditer(line))
        if not labels:
            continue
        inline = _NUMBER.search(line, labels[0].end())
        if inline:
            for label in labels:
                value = re.match(r"[\s:=,|]*(\d+(?:\.\d+)?)", line[label.end():])
                if value:
                    yield label.lastgroup, Decimal(value[1])
        elif index + 1 < len(lines):
            following = lines[index + 1]
            if not re.fullmatch(r"[\d.\s,|包括]+", following):
                continue
            numbers = _NUMBER.findall(following)
            # 下方可能再列出各类学分。只有明确出现分类表头时才允许多余数字。
            if len(numbers) == len(labels) or ("其中" in line and len(numbers) > len(labels)):
                for label, value in zip(labels, numbers):
                    yield label.lastgroup, Decimal(value)


def audit(rows, lines) -> list[str]:
    """遇到重修、缺分、等级制等计分口径不明确的情形，跳过相关比较。"""
    if not rows or any(r.get("attempt") not in (None, "", "1", 1) or r.get("exam") in ("重修", "补考") for r in rows):
        return []
    official = {}
    for key, value in _summaries(lines):
        official.setdefault(key, set()).add(value)

    def column(key):
        values = [str(r.get(key, "")).strip() for r in rows]
        if all(_NUMBER.fullmatch(v) and len(v) <= 12 for v in values):
            return list(map(Decimal, values))
        return []

    credits = column("credit")
    total = sum(credits)
    if not total:
        return []

    def weighted(values):
        return sum(c*v for c, v in zip(credits, values)) / total

    computed = {}
    scores = column("score")
    if scores and min(scores) >= 60 and max(scores) <= 100:
        computed["学分"] = [total]
        computed["加权均分"] = [weighted(scores)]
        # 未注明权重时，两种常见算法都对不上才提醒。
        computed["平均成绩"] = [sum(scores)/len(scores), weighted(scores)]
    points = column("gpa")
    if points and min(points) > 0:
        computed["平均绩点"] = [weighted(points)]

    warnings = []
    for key, values in computed.items():
        expected = official.get(key, set())
        if len(expected) != 1:
            continue
        ref = next(iter(expected))
        precision = Decimal(1).scaleb(ref.as_tuple().exponent)
        if precision < Decimal("0.000001"):
            continue
        if any((v if key == "学分" else v.quantize(precision, ROUND_HALF_UP)) == ref for v in values):
            continue
        detail = " 或 ".join(dict.fromkeys(f"{v:.2f}" for v in values))
        warnings.append(f"{key}与原件不同：原件 {ref}，按识别课程计算为 {detail}。请核对课程和计分范围。")
    return warnings

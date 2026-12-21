"""学业和推免试算。所有输入来自本次方案，分数用十进制计算。"""
import re
from decimal import Decimal as D, InvalidOperation, ROUND_HALF_UP, ROUND_DOWN


def num(value, label, limit=1000000):
    try:
        n = D(str(value).strip())
    except InvalidOperation:
        raise ValueError(f"{label}需要填写数字") from None
    if not n.is_finite() or not 0 <= n <= limit or n.as_tuple().exponent < -12:
        raise ValueError(f"{label}请填 0 至 {limit} 之间的数字，最多 12 位小数")
    return n


def show(value):
    return None if value is None else float(value.quantize(D(".01"), rounding=ROUND_HALF_UP))


def pairs(text, label):
    # 逐项解析校方的换算表，录入错误直接指出是哪一项。
    output = {}
    for term in str(text).replace("，", ",").split(","):
        if not term.strip():
            continue
        key, _, value = term.partition("=")
        if not key.strip() or key.strip() in output:
            raise ValueError(f"{label}项目为空或重复：{term}")
        output[key.strip()] = num(value, label + term)
    return output


# 等级和百分制共用校方换算表，等级只做精确匹配。
LEVEL = re.compile(r"[A-F][+-]?|优秀?|良好?|中等?|及格|不及格")
PASS = {"CR", "通过", "合格", "P", "免修"}
FAIL = {"不合格", "不通过", "未通过", "NP"}


def grades(rows, rule):
    scale = num(rule.get("scale", 4), "满绩点", 100)
    if not scale:
        raise ValueError("满绩点需要大于零")
    mapping = pairs(rule.get("mapping", ""), "换算表")
    bands = sorted(((num(k, "分数线", 100), v) for k, v in mapping.items() if not LEVEL.fullmatch(k)), reverse=True)
    details, groups = [], {}
    for i, row in enumerate(rows):
        name = row.get("name") or "未命名课程"
        line = {"reason": "", "points": None}
        details.append(line)
        if row.get("exclude") == "排除":
            line["reason"] = "手动排除"
            continue
        credit = num(row.get("credit"), name + "学分")
        raw = str(row.get("score", "")).strip()
        point_only = raw == "绩点制"
        level = point_only or LEVEL.fullmatch(raw)
        binary = raw in PASS or raw in FAIL
        score = None if binary or level else num(raw, name + "成绩", 100)
        if score is None:
            earned_credit = raw not in FAIL and raw != "不及格" and not raw.startswith("F")
        else:
            earned_credit = score >= num(rule.get("pass", 60), "及格线", 100)
        point = None
        if not binary:
            if row.get("gpa") not in ("", None):
                point = num(row["gpa"], name + "绩点", scale)
            elif level:
                point = mapping.get(raw)
                if point is not None and point > scale:
                    raise ValueError(f"{name} 等级换算超过满绩点")
            else:
                point = next((v for k, v in bands if score >= k), None)
                if point is None or point > scale:
                    raise ValueError(f"{name} {raw} 分缺有效换算区间，请补录绩点或修改换算表")
        if point_only:
            earned_credit = point is not None and point > 0
        line.update(earned=earned_credit, missing=bool(level and point is None))
        key = row.get("code") or ("独立课程", i)
        attempt = num(row.get("attempt") or 1, "修读次数")
        if not attempt or attempt % 1:
            raise ValueError(f"{name}修读次数请填正整数")
        groups.setdefault(key, []).append((attempt, score, point, credit, line))

    earned = credits = score_credits = weighted = quality = D(0)
    for group in groups.values():
        mode = rule.get("repeat", "最高")
        if len(group) > 1 and mode == "待核对":
            raise ValueError("存在同代码课程，请先核对重修规则")
        if len(group) > 1 and mode == "最新" and len({r[0] for r in group}) < len(group):
            raise ValueError("同一课程的修读次数请按先后分开填写")
        # 毕业学分每门只拿一次。全部修读都计绩时，绩点分母仍需按次累加。
        earned += max((r[3] for r in group if r[4]["earned"]), default=0)
        # 混合成绩重修按绩点比较，纯百分制仍按原始分数比较。
        rank_column = 2 if any(r[1] is None for r in group) else 1
        if len(group) > 1 and mode == "最高" and any(r[4]["missing"] for r in group):
            raise ValueError("重修成绩中有等级缺绩点，请补录绩点或设置换算表")
        best = max(group, key=lambda r: r[0] if mode == "最新" else (
            r[rank_column] if r[rank_column] is not None else -1, r[0]))
        for entry in group:
            _, score, point, credit, line = entry
            if mode != "全部" and entry is not best:
                line["reason"] = f"重修取{mode}"
            elif line["missing"]:
                line["reason"] = "缺等级换算，暂未计绩点"
            elif point is None:
                line["reason"] = "仅计毕业学分" if line["earned"] else "未通过"
            else:
                credits += credit
                quality += credit * point
                # 校方只给等级和绩点时，均分分母也要排除该门课。
                if score is not None:
                    weighted += credit * score
                    score_credits += credit
                line.update(points=show(credit * point), gpa=show(point))
    return dict(earned=earned, credits=credits, weighted=weighted, quality=quality, details=details,
                gpa=quality / credits if credits else None, avg=weighted / score_credits if score_credits else None,
                scoreCredits=score_credits)


def bonus(claims, rule, states):
    caps = pairs(rule.get("caps", ""), "类别上限")
    totals, best, notes = {}, {}, []
    for i, item in enumerate(claims):
        if item.get("state") not in states:
            continue
        name = item.get("name", "")
        value = num(item.get("value"), name + "分数")
        if item["state"] != "核准":
            for field in ("level", "author", "role"):
                value *= num(item.get(field) or 1, name + "折算系数", 100)
        key = (item.get("work") or i) if rule.get("stack") != "累加" else i
        if key in best:
            notes.append(f"{key} 取最高，扣减 {show(min(value, best[key][0]))}")
            if value <= best[key][0]:
                continue
        best[key] = (value, item.get("category") or "其他", name)
    for value, category, name in best.values():
        notes.append(f"{name} +{show(value)}")
        totals[category] = totals.get(category, D(0)) + value
    for category, value in totals.items():
        if category in caps and value > caps[category]:
            notes.append(f"{category} 封顶扣减 {show(value - caps[category])}")
            totals[category] = caps[category]
    total = sum(totals.values(), D(0))
    cap = num(rule["cap"], "总额上限") if rule.get("cap") not in (None, "") else total
    if total > cap:
        notes.append(f"总额封顶扣减 {show(total-cap)}")
    return min(total, cap), notes

def qualification(checks, metrics):
    # 同一个任选组满足一条就通过。例外条款生效时按填写的依据豁免。
    items, groups = [], {}
    for i, row in enumerate(checks):
        target = num(row.get("target"), "门槛")
        current = metrics.get(row.get("metric"), row.get("current"))
        gap = None
        if current not in (None, ""):
            actual = current if isinstance(current, D) else num(current, "当前值")
            gap = max(D(0), actual-target if row.get("op") == "至多" else target-actual)
        status = "待核对" if gap is None else "未达标" if gap else "满足"
        if row.get("exception"):
            status = "豁免"
        items.append(dict(status=status, gap=show(gap), current=show(actual) if gap is not None else None))
        groups.setdefault(row.get("group") or i, []).append(status)
    outcomes = [("满足" if {"满足", "豁免"}.intersection(g) else "待核对" if "待核对" in g else "未达标")
                for g in groups.values()]
    state = "未达标" if "未达标" in outcomes else "待核对" if not outcomes or "待核对" in outcomes else "全部满足"
    return {"state": state, "items": items}


def calculate(payload):
    rule = payload.get("rule", {})
    rows = payload.get("course", [])
    claims = payload.get("claim", [])
    seen = set()
    for row in claims:
        key = (row.get("batch"), str(row.get("certificate", "")).strip().casefold())
        if key[1] and key in seen:
            raise ValueError("同批证书重复，请在原记录上更新认定结果")
        seen.add(key)
    base = grades(rows, rule)
    ranks = sorted(payload.get("rank", []), key=lambda x: x.get("date", ""))
    rank = None
    history = []
    for r in ranks:
        count = num(r.get("total"), "总人数")
        place = num(r.get("place"), "名次", count)
        if not place or place % 1 or count % 1:
            raise ValueError("名次和人数请填正整数")
        ratio = None if r.get("tie") == "待核对" else place * 100 / count
        history.append({**r, "percent": show(ratio)})
        if r.get("scope") == rule.get("scope", "专业"):
            rank = ratio

    # 预测和假设逐层纳入待认定项目、模拟选课，原成绩始终保留。
    scenarios = []
    states = {"核准"}
    for label, extra in [("核准", "核准"), ("预测", "待认定"), ("假设", "假设")]:
        if extra == "待认定":
            states.update(["提交", "补交", "复核"])
        states.add(extra)
        result = grades(rows + payload.get("candidate", []), rule) if extra == "假设" else base
        points, notes = bonus([c for c in claims if not rule.get("batch") or c.get("batch") == rule["batch"]], rule, states)
        avg = result["avg"]
        if rule.get("basis") == "绩点折百分制" and result["gpa"] is not None:
            avg = result["gpa"] * 100 / num(rule.get("scale", 4), "满绩点")
        # 校方可能要求先把学业分保留两位，或在总分环节直接截尾。
        if rule.get("rounding") == "先舍入学业分" and avg is not None:
            avg = avg.quantize(D(".01"), rounding=ROUND_HALF_UP)
        weight = num(rule.get("weight", 90), "学业权重", 100)
        contribution = points * num(rule.get("bonusWeight", 100), "加分权重", 100) / 100
        total = avg * weight / 100 + contribution if avg is not None else None
        if total is not None:
            rounding = ROUND_DOWN if rule.get("rounding") == "总分截尾" else ROUND_HALF_UP
            total = total.quantize(D(".01"), rounding=rounding)
        # 绩点折算只参与综合计分。要求原始课程均分的资格条件仍用学分加权值。
        metrics = {"加分": points, "综合分": total, "绩点": result["gpa"], "均分": result["avg"], "排名比例": rank, "学分": result["earned"]}
        check = qualification(payload.get("threshold", []), metrics)
        gap = max(D(0), num(rule.get("graduate") or 0, "毕业学分") - result["earned"])
        scenarios.append(dict(label=label, notes=notes, gap=show(gap), check=check,
                              academic=show(avg), contribution=show(contribution), load=show(result["credits"]),
                              metrics={k: show(v) for k, v in metrics.items()}))
    remaining = num(rule.get("remaining") or 0, "剩余学分")
    target = num(rule.get("target") or 0, "目标绩点")
    scale = num(rule.get("scale", 4), "满绩点")
    goal = {}
    if remaining and target:
        combined = base["credits"] + remaining
        need = (target * combined - base["quality"]) / remaining
        goal = dict(required=show(max(D(0), need)), ceiling=show((base["quality"] + remaining*scale)/combined), over=need > scale)
    terms = []
    for term in sorted({r.get("term", "") for r in rows}):
        part = grades([r for r in rows if r.get("term", "") == term], rule)
        terms.append(dict(name=term, gpa=show(part["gpa"]), avg=show(part["avg"])))
    return dict(base={k: show(v) if isinstance(v, D) else v for k, v in base.items()},
                history=history, terms=terms, goal=goal, scenarios=scenarios)

"""本机工具层。把已有业务能力注册成模型可调用、程序受控的工具。

只读工具直接执行并返回结构化结果；写入类工具由运行时逐次确认。
工具返回值统一带来源、执行状态和缺项，供模型决定下一步。
"""
from .. import db
from . import conditions, profile_extract
from .assistant_tools import _records

# 每个工具允许哪些智能体调用。工具定义只下发给这些角色，执行时再校验一次。
LOCAL_ROLES = {
    "get_grades": ("综合规划", "学业分析", "申请与面试"),
    "get_rank": ("综合规划", "学业分析", "保研定位", "申请与面试"),
    "get_application_progress": ("综合规划", "申请与面试"),
    "get_profile_status": ("综合规划", "学业分析", "保研定位", "申请与面试"),
    "get_policy": ("综合规划", "保研定位", "学业分析", "申请与面试"),
    "get_positioning": ("综合规划", "保研定位"),
    "match_materials": ("综合规划", "申请与面试"),
    "export_materials": ("综合规划", "申请与面试"),
}

# 工具名到界面文案。
LABELS = {
    "get_grades": "查询成绩",
    "get_rank": "查询排名",
    "get_application_progress": "查询申请进度",
    "get_profile_status": "查询档案",
    "get_policy": "查询政策",
    "get_positioning": "院校定位",
    "match_materials": "匹配材料",
    "export_materials": "合并导出",
}

# 写入类工具需要逐次确认。
WRITE_TOOLS = {"export_materials"}
# 会读取个人记录的工具，计入“每轮最多四次”的预算。导出是交付动作，不计入。
PERSONAL_RECORD_TOOLS = {"lookup_student_records", *(set(LOCAL_ROLES) - WRITE_TOOLS)}

# 各工具声明的参数。模型传未声明的字段直接报错，不静默忽略。
ARGUMENTS = {
    "get_grades": (),
    "get_rank": (),
    "get_application_progress": (),
    "get_profile_status": (),
    "get_policy": ("school", "college", "year"),
    "get_positioning": ("keyword", "year"),
    "match_materials": ("school", "college", "year", "stage"),
    "export_materials": ("school", "college", "year", "stage"),
}

SCHEMA = {
    "get_grades": {"type": "function", "function": {
        "name": "get_grades",
        "description": "查询本人已导入课程的学分、加权均分和绩点。用户问成绩、均分、绩点或学分时调用。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    "get_rank": {"type": "function", "function": {
        "name": "get_rank",
        "description": "查询本人专业排名、专业总人数和排名比例。用户问排名或前百分之几时调用。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    "get_application_progress": {"type": "function", "function": {
        "name": "get_application_progress",
        "description": "查询本人进行中的申请及每所学校的必交材料缺项。用户问申请进度或还缺什么材料时调用。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    "get_profile_status": {"type": "function", "function": {
        "name": "get_profile_status",
        "description": "查询本人档案完整度和建议补充的字段。用户问档案缺什么或资料是否完整时调用。",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    "get_policy": {"type": "function", "function": {
        "name": "get_policy",
        "description": "查询本校或目标院校的推免政策原文节选。用户问保研条件、推免细则或资格要求时调用。",
        "parameters": {"type": "object", "properties": {
            "school": {"type": "string", "description": "学校全称，省略表示本校"},
            "college": {"type": "string", "description": "学院，可选"},
            "year": {"type": "string", "description": "年份，可选"}},
            "additionalProperties": False}}},
    "get_positioning": {"type": "function", "function": {
        "name": "get_positioning",
        "description": "按本人档案和院校通知给出申请候选，附原文链接和核验状态。用户问能申请哪些学校或院校定位时调用。",
        "parameters": {"type": "object", "properties": {
            "keyword": {"type": "string", "description": "学校关键词，可选"},
            "year": {"type": "string", "description": "申请年份，可选"}},
            "additionalProperties": False}}},
    "match_materials": {"type": "function", "function": {
        "name": "match_materials",
        "description": "按目标学校的通知清单匹配本机材料，返回清单、缺项和可用原件。用户问材料怎么准备或还差什么时调用。",
        "parameters": {"type": "object", "properties": {
            "school": {"type": "string", "description": "学校全称，必填"},
            "college": {"type": "string", "description": "学院，可选"},
            "year": {"type": "string", "description": "申请年份，可选"},
            "stage": {"type": "string", "enum": ["预推免", "夏令营", "直博"], "description": "批次，可选"}},
            "required": ["school"], "additionalProperties": False}}},
    "export_materials": {"type": "function", "function": {
        "name": "export_materials",
        "description": "把匹配好的材料按官网顺序合并成 PDF，生成后供预览下载。需要用户确认。",
        "parameters": {"type": "object", "properties": {
            "school": {"type": "string", "description": "学校全称，必填"},
            "college": {"type": "string", "description": "学院，可选"},
            "year": {"type": "string", "description": "申请年份，可选"},
            "stage": {"type": "string", "enum": ["预推免", "夏令营", "直博"], "description": "批次，可选"}},
            "required": ["school"], "additionalProperties": False}}},
}


def tools(role):
    """返回该角色可用的本机工具定义。"""
    return [SCHEMA[name] for name, roles in LOCAL_ROLES.items() if role in roles]


def allowed(role, name):
    return name in LOCAL_ROLES and role in LOCAL_ROLES[name]


def _check(args, names):
    if not isinstance(args, dict) or set(args) - set(names):
        raise ValueError("工具参数不正确")
    return {k: v for k, v in args.items() if v not in (None, "")}


def _text(args, key, limit):
    value = args.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{key} 参数不正确")
    return value.strip()


def _number(value):
    # study.grades 返回 Decimal，传给模型前转成 float。
    return None if value is None else float(value)


def _snippets(text, pattern="", limit=5):
    import re
    lines = [x.strip() for x in re.split(r"[\n。；]", text or "")]
    return list(dict.fromkeys(x for x in lines
                              if 6 <= len(x) <= 190 and (not pattern or re.search(pattern, x))))[:limit]


def _grades(user):
    from . import study
    rows = _records(user, ["course", "studyRule"])
    courses = [r["data"] for r in rows if r["kind"] == "course"]
    if not courses:
        return {"提示": "本机还没有课程记录，请先在学业与推免上传成绩单"}
    rule = next((r["data"] for r in rows if r["kind"] == "studyRule"), {})
    result = study.grades(courses, {"repeat": "待核对", **rule})
    return {k: _number(result.get(k)) for k in ("gpa", "avg", "earned", "credits", "scoreCredits")}


def _rank(user):
    p = profile_extract.profile()
    return {"学校": p.get("undergrad_school"), "专业": p.get("major"),
            "名次": p.get("rank"), "专业人数": p.get("rank_total"),
            "排名比例": conditions.profile_rank_percent(p)}


def _progress(user):
    from . import applications
    rows = []
    for entry in db.q("SELECT id FROM applications WHERE archived=0 ORDER BY deadline LIMIT 30"):
        app = applications.get_application(entry["id"])
        rows.append({"学校": app["school_name"], "学院": app["college_name"],
                     "批次": app.get("batch"), "状态": app.get("status"),
                     "截止": app.get("deadline") or "待核实",
                     "缺项": app.get("missing_required") or []})
    return {"申请": rows}


def _profile_status(user):
    p = profile_extract.profile()
    fields = ("undergrad_school", "major", "grad_year", "rank", "rank_total", "qualification", "gpa")
    missing = [profile_extract.FIELD_LABELS[k] for k in fields if not p.get(k)]
    if not p.get("cet6") and not p.get("cet4"):
        missing.append("英语成绩")
    return {"已填": {k: p.get(k) for k in fields if p.get(k)}, "待补充": missing}


def _policy(user, args, cancel):
    from . import official_lookup
    p = profile_extract.profile()
    school = _text(args, "school", 60) or p.get("undergrad_school") or ""
    if not school:
        return {"提示": "档案里还缺本科院校，请先填写或直接在问题里给出学校"}
    college = _text(args, "college", 60) or p.get("undergrad_college", "")
    year = _text(args, "year", 4)
    entries = official_lookup.search(school, college=college, year=year, purpose="policy", cancel=cancel)
    rows = [{"标题": e.get("title"), "链接": e.get("url"), "年份": e.get("year"),
             "批次": e.get("stage"),
             "原文": _snippets(e.get("text"), "排名|课程|加分|英语|处分|推荐条件|综合成绩|必修|学分|成绩要求")}
            for e in entries if e.get("school") == school]
    return {"学校": school, "通知": rows}


def _positioning(user, args, cancel):
    from . import notices, official_lookup, positioning
    p = profile_extract.profile()
    keyword = _text(args, "keyword", 40)
    year = _text(args, "year", 4)
    pool = notices.search({"discipline": p.get("major", ""), "per_page": 100})["items"]
    if keyword:
        pool = [n for n in pool if keyword in n.get("school", "")]
    rows = []
    seen = set()
    for n in pool:
        if not official_lookup._matches(n.get("title", ""), "apply") or not positioning.available(n):
            continue
        school = n.get("school") or ""
        if n.get("is_aggregator") or not school or school in seen:
            continue
        if year and str(n.get("year") or "") != year:
            continue
        if not official_lookup._official(school, n.get("url", "")):
            continue
        seen.add(school)
        verified = official_lookup.verify(n, cancel=cancel)
        verdict = conditions.compare(p, dict(verified, raw_text=verified.get("text", "")), verified=True)
        tier, reason = positioning.assess(p, verified, verdict)
        rows.append({"学校": verified.get("school"), "学院": verified.get("college"),
                     "通知": verified.get("title"), "链接": verified.get("url"),
                     "年份": verified.get("year"), "批次": verified.get("stage"),
                     "核验状态": verdict.get("status"), "建议": tier, "原因": reason})
        if len(rows) >= 5:
            break
    return {"候选": rows}


def _notice(user, args, cancel):
    """按学校、学院、年份和批次确定唯一适用的通知。"""
    from . import official_lookup
    school = _text(args, "school", 60)
    if not school:
        raise ValueError("请提供学校全称")
    college = _text(args, "college", 60)
    year = _text(args, "year", 4)
    stage = _text(args, "stage", 8)
    entries = official_lookup.search(school, college=college, year=year, purpose="apply", cancel=cancel)
    confirmed = []
    for e in entries:
        if e.get("school") != school or not e.get("verified"):
            continue
        if year and str(e.get("year") or "") != year:
            continue
        if stage and stage not in (e.get("stage") or "") + (e.get("title") or ""):
            continue
        confirmed.append(e)
    if not confirmed:
        return None
    latest = max(int(e.get("year") or 0) for e in confirmed)
    return next(e for e in confirmed if int(e.get("year") or 0) == latest)


def _plan_items(plan):
    return [{"label": i["label"], "required": i["required"],
             "matches": [{"name": m["name"]} for m in i["matches"]]} for i in plan["items"]]


def _match(user, args, cancel, extra_files=None):
    from . import assistant_bundle
    chosen = _notice(user, args, cancel)
    if not chosen:
        return {"提示": f"没核实到 {_text(args, 'school', 60)} 的适用通知，先补学校、学院和年份"}
    plan = assistant_bundle.plan(user, chosen, extra_files)
    return {"学校": chosen.get("school"), "依据": chosen.get("title"),
            "来源": {"title": chosen.get("title"), "url": chosen.get("url"), "verified": True},
            "items": _plan_items(plan), "缺项": plan["missing"],
            "警告": plan["warnings"], "草稿": plan["draft"]}


def run(user, role, name, args, cancel=None, extra_files=None):
    """执行只读本机工具。写入类工具由运行时确认后调用 export()。"""
    if not allowed(role, name):
        raise PermissionError("当前智能体没有这项工具权限")
    if name in WRITE_TOOLS:
        raise PermissionError("写入类工具需要先确认")
    args = _check(args, ARGUMENTS[name])
    if name == "get_grades":
        return _grades(user)
    if name == "get_rank":
        return _rank(user)
    if name == "get_application_progress":
        return _progress(user)
    if name == "get_profile_status":
        return _profile_status(user)
    if name == "get_policy":
        return _policy(user, args, cancel)
    if name == "get_positioning":
        return _positioning(user, args, cancel)
    if name == "match_materials":
        return _match(user, args, cancel, extra_files)
    raise ValueError("没有这个本机工具")


def export(user, role, args, output, cancel=None, extra_files=None):
    """确认后执行合并导出，返回产物信息。"""
    if not allowed(role, "export_materials"):
        raise PermissionError("当前智能体没有这项工具权限")
    args = _check(args, ARGUMENTS["export_materials"])
    from . import assistant_bundle
    chosen = _notice(user, args, cancel)
    if not chosen:
        raise ValueError(f"没核实到 {_text(args, 'school', 60)} 的适用通知，无法导出")
    plan = assistant_bundle.plan(user, chosen, extra_files)
    pages = assistant_bundle.export(user, plan, output, cancel=cancel)
    return {"依据": chosen.get("title"),
            "来源": {"title": chosen.get("title"), "url": chosen.get("url"), "verified": True},
            "pages": pages, "draft": plan["draft"], "缺项": plan["missing"],
            "警告": plan["warnings"], "items": _plan_items(plan)}

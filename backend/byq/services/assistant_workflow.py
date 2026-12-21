"""综合助手的本机任务。只用本人问题选择工具，网页和模型回复都没有操作权限。"""
import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .. import config, db
from . import conditions, notices, positioning, profile_extract

ALIASES = {
    "华东师大":"华东师范大学", "华师大":"华东师范大学", "武大":"武汉大学", "川大":"四川大学",
    "西南民大":"西南民族大学", "清华":"清华大学", "北大":"北京大学", "浙大":"浙江大学",
    "复旦":"复旦大学", "上交":"上海交通大学", "北航":"北京航空航天大学", "哈工大":"哈尔滨工业大学",
    "中科大":"中国科学技术大学", "南大":"南京大学", "中大":"中山大学", "西交":"西安交通大学",
     "同济":"同济大学", "北师大":"北京师范大学", "华科":"华中科技大学",
}
LOCAL_ROLES = {"综合规划","申请与面试","保研定位","学业分析"}
PACK = re.compile(r"整理|打包|合[并成]|生成|帮我准备|准备好|组装|汇总|整合|导出|制作|按顺序|配齐|收集|找齐|拼接")
MATERIAL = re.compile(r"材料|资料|附件|证书|奖状|证明|pdf",re.I)
POLICY = re.compile(r"(?:保研|推免|推荐免试).{0,12}(?:政策|条件|细则|规定|资格|加分|准备|怎么|如何|需要|要求|规则|办法|规划|流程|攻略)|(?:怎么|如何|想|准备|怎样|能否|能不能|了解).{0,10}(?:保研|拿到推免|获得推免)")
RECOMMEND = re.compile(r"院校定位|保研定位|申请优先级|择校|选校|推荐.{0,12}(?:院校|学校|大学|高校)|(?:学校|院校|大学).{0,8}推荐|(?:能|可|该|适合).{0,8}(?:申请|报|冲|去).{0,4}(?:哪|什么)|(?:哪些|什么).{0,6}(?:学校|院校|大学).{0,8}(?:申请|适合|报考|推荐)")
YEAR = re.compile(r"20\d{2}")
COLLEGE = re.compile(r"(?:计算机(?:科学与技术|科学与工程|科学|与软件|与信息工程)?|电子信息|软件(?:工程)?|信息与电子工程|人工智能|通信工程|数据科学与工程|经济管理|经济|管理|法|文|数学|外国语|教育|物理|网络空间安全|测绘|商|医学)学院")
DEFAULT_LIST = ["个人简历","本科成绩单","专业排名证明","英语成绩证明","科研成果","获奖证书"]


@lru_cache(maxsize=1)
def school_names():
    rows = json.loads((Path(__file__).parent.parent / "data/universities.json").read_text(encoding="utf8"))
    return sorted({r["school"] for r in rows},key=len,reverse=True)


def targets(text):
    # 长校名优先，避免把附属学院和母校同时选中。
    found = []
    for name in school_names():
        if name in text:
            found.append(name)
            text = text.replace(name," ")
    for alias, name in ALIASES.items():
        if alias in text and name not in found:
            found.append(name)
    return found


def route(question, role, previous=None, attached=False):
    # 整句是寒暄才本机回应，带问题或附件时继续走正常任务。
    if role=="综合规划" and not attached and re.fullmatch(
            r"(?:你好呀?|您好|你好啊|哈[喽啰罗]|嗨|在吗|早上好|早安|中午好|下午好|晚上好|hi|hello|hey)[\s，,。.!！?？~～👋]*",
            question.strip(),re.I):
        return dict(kind="identity",greeting=True)
    if re.fullmatch(r"(?:你好[，, ]*)?(你是谁|你是干嘛的|你能做什么|你能干什么|介绍一下自己)[？?。！!]*",question.strip()):
        return dict(kind="identity")
    if role in ("心理支持","成长助手"):
        return None
    if re.fullmatch(r"[?？]+",question.strip()):
        return dict(kind="clarify")
    if role not in LOCAL_ROLES:
        return None
    text = re.sub(r"\s+","",question)
    schools = targets(text)
    period = YEAR.search(text)
    college = COLLEGE.search(text)
    previous = previous or {}
    kind = None
    # 排除项按学校分别保存，用户可在长期记忆里单独停用。
    exclusion = re.fullmatch(r"(?:请|帮我)?记住[，,:：]?(?:以后)?(?:不要再?|别再?|不|不用)(?:给我|向我)?推荐(.+?)[。！]?",text)
    if exclusion:
        rest = exclusion[1]
        for school in schools:
            rest = rest.replace(school,"")
        for alias,school in ALIASES.items():
            if school in schools:
                rest = rest.replace(alias,"")
        return dict(kind="remember",exclude=True,schools=schools if re.fullmatch("[和、，,及]*",rest) else [])
    if re.search("记住|存入记忆|写进长期记忆|记到长期记忆|写入长期记忆|加入长期记忆|记下来|记一下", text) and not re.search("别记|不用|无需|不要|别把|忘记|不想|假如|如果|比如|朋友|同学|记住了|记住吗|记住没",text):
        return dict(kind="remember",schools=schools)
    if re.search("记住了|记得|记忆里|目标院校是(?:哪|什么|谁|[？?]|$)|写进去了吗|保存了吗",text):
        return dict(kind="recall")
    if re.search("我的绩点是多少|我的均分|总学分|加权均分|现在绩点|绩点多少|成绩怎么样|绩点是多少",text) and not MATERIAL.search(text) and not schools:
        return dict(kind="grades")
    if re.search("专业排名|我的排名|排名多少",text) and not schools and not MATERIAL.search(text) and not RECOMMEND.search(text) and not POLICY.search(text):
        return dict(kind="rank")
    if re.search("申请进度|缺失材料|还缺什么材料|材料缺口",text) and not schools and not attached:
        return dict(kind="progress")
    if re.search("检查.{0,6}(档案|个人信息)|档案.{0,8}(缺|完善|完整)",text):
        return dict(kind="profile")
    if re.search("替我提交|自动提交|帮我提交|帮我发送|替我发送|代我提交|发邮件给|代我报名",text):
        kind = "blocked"
    elif attached or (MATERIAL.search(text) and (PACK.search(text) or schools or "申请材料" in text) and not re.search("保研需要准备|保研要准备",text)):
        kind = "bundle"
    elif RECOMMEND.search(text) or (schools and re.search("能报|能申|能去|卡本科|双一流|值得|推荐吗|申请条件|有希望|能不能上|符合|适合|可以申|可以报|冲刺|接收|预推免|夏令营",text)):
        kind = "recommend"
    elif POLICY.search(text) or ("推免" in text and re.search("本校|学院|大一|大二",text)):
        kind = "policy"
    elif previous.get("kind") in ("bundle","policy","recommend") and (college or schools or period or re.search("继续|换成|再查|重新|那我|这所|这家|这个学院|合并|打包|这份|查一下",text)):
        kind = previous["kind"]
    if not kind:
        return None
    # 补充学院或年份时沿用上一轮的合并请求，重新询问清单时只展示匹配结果。
    follow = previous.get("kind")==kind and not MATERIAL.search(text) and bool(college or period or schools)
    if not schools and previous.get("kind") == kind:
        schools = previous.get("schools",[])
    return dict(kind=kind, schools=schools[:4],
                college=college[0] if college else (previous.get("college","") if schools==previous.get("schools") else ""),
                year=period[0] if period else (previous.get("year","") if schools==previous.get("schools") else ""),
                stage=next((s for s in ("预推免","夏令营","直博") if s in text),previous.get("stage","") if follow else ""),
                export=bool(attached or PACK.search(text) or (follow and previous.get("export"))) and not re.search("别合并|不要合并|不要生成|不用打包|只查|只看|先看",text))


def output_path(owner,key):
    if not re.fullmatch("[0-9a-f]{32}",key):
        raise LookupError("没有这个任务")
    folder = hashlib.sha256(owner.encode()).hexdigest()
    return config.EXPORTS_DIR / "assistant" / folder / (key+".pdf")


def source(item):
    url = item.get("url","")
    if urlsplit(url).scheme not in ("http","https"):
        return None
    return dict(title=item.get("title") or item.get("school") or "学校官网",url=url,verified=item.get("verified") is True)


def evidence(turn, entries):
    seen = set()
    for item in entries:
        link = source(item)
        if link and link["url"] not in seen:
            turn.state["workflow"]["sources"].append(link)
            seen.add(link["url"])


def progress(turn, message):
    turn.check()
    if str(db.get_setting("ops_user_id") or "test-local") != turn.user:
        raise PermissionError("账号已切换，请重新发起任务")
    turn.trace.append(message)
    turn.flush()


def lookup(turn, school, college, year, purpose):
    from . import official_lookup
    progress(turn, f"查找{school}{college}的官方通知")
    try:
        entries = official_lookup.search(school,college=college,year=year,purpose=purpose,cancel=turn.cancel)
    except Exception as exc:
        turn.check()
        logging.warning("官网查询失败 school=%s error=%s",school,type(exc).__name__)
        turn.state["workflow"]["warnings"].append(f"{school}官网访问失败，请稍后重试。")
        return []
    turn.check()
    return [e for e in entries if e.get("school")==school]


def applicable(entries,task):
    result = []
    for row in entries:
        if not row.get("verified") or not source(row):
            continue
        if task["year"] and str(row.get("year") or "")!=task["year"]:
            continue
        if task["stage"] and task["stage"] not in (row.get("stage") or "") + row["title"]:
            continue
        result.append(row)
    return result


def snippets(text, pattern, limit=5):
    # 保留原文中的数字和限定条件，避免用模型补写政策。
    lines = [x.strip() for x in re.split(r"[\n。；]",text or "")]
    return list(dict.fromkeys(x for x in lines if 6<=len(x)<=190 and re.search(pattern,x)))[:limit]


def policy(turn,task,profile):
    school = next(iter(task["schools"]),profile.get("undergrad_school",""))
    college = task["college"] or profile.get("undergrad_college","")
    major = profile.get("major","")
    if not college and ("计算机" in major or (major=="软件工程" and school=="西南民族大学")):
        college = "计算机学院"
        turn.state["workflow"]["warnings"].append("按专业先查计算机学院。可在个人档案填写本科院系，或直接回复学院全称。")
    heading = " · ".join(filter(None,[school, major, profile.get("grade")]))
    answer = [f"按你的档案看，{heading}。" if heading and school==profile.get("undergrad_school") else "先核对本校推荐资格，再准备外校接收申请。"]
    entries = []
    if school:
        task.update(schools=[school],college=college)
        entries = lookup(turn,school,college,task["year"],"policy")
        evidence(turn,entries)
    else:
        answer.append("档案里还缺本科院校。直接回复学校和学院全称，就能继续查细则。")
    confirmed = applicable(entries,task)
    for entry in confirmed[:2]:
        quotes = snippets(entry.get("text"),"排名|课程|加分|英语|处分|推荐条件|综合成绩|必修|学分|成绩要求")
        if quotes:
            answer.extend([entry["title"]+"（原文节选）",*["· "+s for s in quotes]])
    if school and not confirmed:
        answer.append(f"暂时没有核实到{school}{college}的适用细则，具体排名比例、英语线和竞赛加分需要等学院原文确认。")
    if not task["year"] and profile.get("grad_year"):
        answer.append(f"你是{profile['grad_year']}届，往届办法只用来规划，申请时再核对当届通知。")
    answer.extend(["","建议先做这三件事"])
    rank = conditions.profile_rank_percent(profile)
    answer.append("1. "+(f"目前专业排名约前 {rank:.1f}%，核对学院采用的排名口径和计分课程。" if rank else "把成绩单导进学业与推免，向教务老师确认专业人数和排名口径。大一先抓必修课和学分。"))
    answer.append("2. "+("保留英语成绩证明，按目标院系核对有效期和分数要求。" if profile.get("cet6") else "尽早安排英语四、六级，留好成绩证明。"))
    answer.append("3. 选一个感兴趣的方向做课程项目，保存报告、代码和获奖证明。参加竞赛前先核对学院认定目录。")
    return "\n".join(answer)


def rank_text(profile):
    ratio = conditions.profile_rank_percent(profile)
    if not ratio or ratio>100:
        return "档案里还缺有效的专业名次和专业总人数。"
    if profile.get("rank") and profile.get("rank_total"):
        return f"你的专业排名是第 {profile['rank']} 名，专业共 {profile['rank_total']} 人，约在前 {ratio:.2f}%。"
    return f"你的专业排名约在前 {ratio:.2f}%。"


def memory_reply(turn, task):
    from . import memory
    question = turn.question.strip()
    if task["kind"]=="remember":
        schools = task["schools"]
        if task.get("exclude"):
            if not 1 <= len(schools) <= 12:
                return "没有写入。请直接列出要排除的学校，例如「记住，以后不要推荐四川大学」。"
            memory.ingest(turn.user,question,turn.role,turn.id,turn.thread,[
                dict(title="择校排除·"+s,content=s,quote=question,explicit=True,importance=1,kind="constraint")
                for s in schools])
            confirmed = excluded_schools(turn.user)
            return "\n".join(s+("已从后续定位中排除。" if s in confirmed else "的排除设置未确认。") for s in schools)
        target = schools and re.search(r"想去|想上|目标|想报|申请|心仪|意向|想考",question)
        value = "、".join(schools) if target else re.sub(
            r"^(请|帮我|麻烦)?(你)?(记住|记下|记一下|把)|(?:写进|写入|加入|存入)(?:长期)?记忆[里中]?[。！]?$","",question).strip(" ：:，")
        if not value or len(value)>500 or re.search("不要|忘掉|删除|密钥|密码|记住了|记得吗",question):
            return "没有写入。请直接说想长期保存的内容。"
        title = "目标院校" if target else "个人偏好" if "以后" in value else value[:24]
        saved = memory.ingest(turn.user,question,turn.role,turn.id,turn.thread,[
            dict(title=title,content=value,quote=question,explicit=True,importance=1,kind="preference",
                 correction=bool(re.search("改为|改成|换成|更新为",question)))])
        if any(r["status"]=="conflicted" for r in saved):
            return f"「{title}」和原记录有冲突。请在长期记忆里确认，当前仍沿用原记录。"
        # 复查当前账号实际可用的版本，只有值和状态都匹配才能回报成功。
        if any(r["title"]==title and r["content"]==value for r in memory.search(turn.user,enabled_only=True)):
            return f"已核对长期记忆，{title}是「{value}」。"
        return "这次没有确认写入。请在长期记忆里检查是否已有同名记录或已停用该项。"
    rows = memory.search(turn.user,enabled_only=True)
    if task["kind"]=="clarify":
        last = history_before(turn)
        if last and re.search("记忆|记住|记下",last["question"]):
            rows = [r for r in rows if r["title"]=="目标院校" or r.get("turnId")==last["id"]]
            if not rows:
                return "刚核对了本机记录，上一条没有保存成功。请重新说一次要记住的内容。"
        else:
            return "上一条哪里没说清？可以直接问依据、指出错误，或让我重新核对。"
    if re.search("院校|学校|想去",question):
        rows = [r for r in rows if r["title"]=="目标院校"]
    return "当前启用的长期记忆\n"+"\n".join(f"· {r['title']}：{r['content']}" for r in rows[:8]) if rows else "当前没有查到对应的已启用记忆。"


def history_before(turn):
    return db.q1("SELECT id,question FROM assistant_turns WHERE thread=? AND owner=? AND id!=? ORDER BY rowid DESC LIMIT 1",
                 (turn.thread,turn.user,turn.id))


def progress_reply():
    from . import applications
    lines = []
    for entry in db.q("SELECT id FROM applications WHERE archived=0 ORDER BY deadline LIMIT 30"):
        app = applications.get_application(entry["id"])
        missing = "、".join(app["missing_required"]) or "当前清单的必交材料已关联"
        lines.append(f"· {app['school_name']} {app['college_name']}｜{app['status']}｜截止 {app.get('deadline') or '待核实'}\n  {missing}")
    return "\n".join(lines) if lines else "还没有进行中的申请。告诉我目标学校和学院，就能先核对材料。"


def bundle(turn, task, profile):
    from . import assistant_bundle, memory
    info = turn.state["workflow"]
    schools = task["schools"]
    if not schools:
        names = [r["content"] for r in memory.search(turn.user,enabled_only=True) if r["title"]=="目标院校"]
        if names:
            schools = targets("、".join(names))
    if len(schools)!=1:
        info["choices"] = [f"帮我整理{s}的申请材料" for s in schools]
        return "这次要整理哪所学校的材料？请给出一所学校和目标学院。" + ("本轮附件仅供当次使用，请随回复重新选择。" if turn.extra_files else "")
    school = schools[0]
    task["schools"] = schools
    entries = lookup(turn,school,task["college"],task["year"],"apply")
    evidence(turn,entries)
    confirmed = [r for r in applicable(entries,task) if r.get("materials")]
    if not task["year"] and confirmed:
        latest = max(int(r.get("year") or 0) for r in confirmed)
        confirmed = [r for r in confirmed if int(r.get("year") or 0)==latest]
    if len(confirmed)>1:
        info["choices"] = list(dict.fromkeys(
            f"整理{school}{r.get('college') or ''}{r.get('year') or ''}年{r.get('stage') or ''}申请材料"
            for r in confirmed))
        info["warnings"].append("同一学校有多份通知，需指定学院和批次后再按官网顺序合并。")
    chosen = confirmed[0] if len(confirmed)==1 else None
    if not chosen:
        chosen = dict(school=school,college=task["college"],verified=False,materials=DEFAULT_LIST,text="")
        info["warnings"].append("通用顺序仅供预整理，补充院系、年份和批次可再查学校要求。")
    progress(turn,"按材料用途和使用范围匹配本机原件")
    plan = assistant_bundle.plan(turn.user,chosen,turn.extra_files)
    if chosen.get("verified") and (not chosen.get("college") or not chosen.get("year") or notices.apply_status(chosen)=="已截止"):
        plan["warnings"].append("请核对院系、年份和有效期，当前只生成草稿。")
        plan["draft"] = True
    info["warnings"].extend(plan["warnings"])
    info["missing"] = plan["missing"]
    info["items"] = [dict(label=i["label"],required=i["required"],matches=[dict(name=m["name"]) for m in i["matches"]])
                     for i in plan["items"]]
    count = sum(len(i["matches"]) for i in plan["items"])
    basis = f"依据《{chosen['title']}》的清单顺序。" if chosen.get("verified") else f"{school}的适用材料清单尚未核实，先按通用清单整理。"
    if not count:
        return basis+"\n没有匹配到可用原件。可点「添加材料」授权本次使用的文件或文件夹。"
    if not task["export"]:
        info["choices"] = [f"按清单合并{school}{task['college']}{task['year']}{task['stage']}申请材料"]
        return basis+f"\n已匹配 {count} 份原件。"
    progress(turn,f"核对 {count} 份原件并合并 PDF")
    output = output_path(turn.user,turn.id)
    output.parent.mkdir(parents=True,exist_ok=True)
    pages = assistant_bundle.export(turn.user,plan,output,cancel=turn.cancel)
    turn.check()
    info.update(pdf=True,pages=pages,draft=plan["draft"])
    label = "草稿" if plan["draft"] else "合并件"
    return basis+f"\n已在本机生成{label}，共 {count} 份原件、{pages} 页。请预览核对，尚未提交学校。"



def excluded_schools(user):
    from . import memory
    return {r["content"] for r in memory.search(user,enabled_only=True)
            if r["title"]=="择校排除·"+r["content"]}


def recommend(turn, task, profile):
    from . import official_lookup
    info = turn.state["workflow"]
    lines = [rank_text(profile)]
    checked = []
    excluded = excluded_schools(turn.user)
    if task["schools"]:
        for school in task["schools"]:
            if school in excluded:
                lines.append(f"{school}已按你的择校偏好排除。可在长期记忆中停用这条设置。")
                continue
            checked.extend(lookup(turn,school,task["college"],task["year"],"apply")[:3])
        if all(s in excluded for s in task["schools"]):
            return "\n".join(lines)
    else:
        progress(turn,"从本机通知筛选专业相符且报名有效的院系")
        pool = notices.search({"discipline":profile.get("major",""),"per_page":100})["items"]
        seen = set(excluded)
        for row in pool:
            turn.check()
            if not official_lookup._matches(row["title"],"apply") or not positioning.available(row) or row.get("is_aggregator") or row.get("school") in seen:
                continue
            if task["year"] and str(row.get("year"))!=task["year"]:
                continue
            if not official_lookup._official(row["school"],row["url"]):
                continue
            seen.add(row["school"])
            progress(turn,"核验"+row["school"]+"的接收通知")
            checked.append(official_lookup.verify(row,cancel=turn.cancel))
            if len(checked)>=5:
                break
    evidence(turn,checked)
    eligible = []
    for row in applicable(checked,task):
        verdict = conditions.compare(profile, dict(row,raw_text=row.get("text","")),verified=True)
        tier, reason = positioning.assess(profile,row,verdict)
        name = f"{row['school']} {row.get('college') or ''} {row.get('year') or ''} {row.get('stage') or ''}".strip()
        details = "；".join(verdict["missing_evidence"][:3])
        if verdict["status"]=="不满足硬性条件":
            lines.append(f"· {name}｜排除。{details}")
        elif not row.get("apply_end") or not positioning.available(row):
            lines.append(f"· {name}｜{'报名已截止' if notices.apply_status(row)=='已截止' else '有效报名时间待核实'}，不列入推荐。")
        elif verdict["status"]!="符合硬性条件" or tier not in ("冲刺","优先核实"):
            lines.append(f"· {name}｜暂不推荐。{details or reason}")
        else:
            eligible.append(f"· {name}｜{tier}，截止 {row['apply_end']}。{verdict['summary']}。{reason}")
            info.setdefault("choices",[]).append(f"整理{name}的申请材料")
        for s in snippets(row.get("text"),"双一流|申请人须|专业排名|本科院校",2):
            lines.append("  原文："+s)
    lines.insert(1, "通过本轮明文条件筛查的候选\n"+"\n".join(eligible) if eligible else "本轮没有核验通过且适合推荐的院系。")
    if not applicable(checked,task):
        lines.append("请补充目标院系和申请年份，或先同步最新通知。")
    if any(s in turn.question for s in ("双一流","卡本科","卡学校","歧视","出身")):
        lines.append("本科背景要求按当届院系原文判断。渠道传闻只作风险提醒，不作为录取结论。")
    return "\n".join(lines)


def run(turn):
    task = turn.local_task
    kind = task["kind"]
    progress(turn,"本机处理 · 本轮不调用外部模型")
    if kind=="identity":
        if task.get("greeting"):
            return "你好！今天想聊点什么？"
        return f"我是保研助手，当前在「{turn.role}」。可以帮你查推免政策、核对院校条件、按学校要求整理申请材料。"
    if kind=="blocked":
        return "没有对外发送或提交。可以先说「帮我整理目标学校的申请材料」，在本机生成 PDF 供你核对。"
    if kind in ("remember","recall","clarify"):
        return memory_reply(turn,task)
    if kind=="progress":
        return progress_reply()
    profile = profile_extract.profile()
    if kind=="rank":
        return rank_text(profile)
    if kind=="grades":
        from . import assistant_tools, study
        courses = assistant_tools._records(turn.user,["course","studyRule"])
        rows = [c["data"] for c in courses if c["kind"]=="course"]
        if not rows:
            return "本机还没有课程记录。请先在「学业与推免」上传成绩单。"
        rule = next((c["data"] for c in courses if c["kind"]=="studyRule"),{})
        grades = study.grades(rows,{"repeat":"待核对",**rule})
        def value(key):
            return f"{grades[key]:.2f}" if grades[key] is not None else "待补充"
        return (f"按本机 {len(rows)} 门课和当前计算规则，累计绩点 {value('gpa')}，"
                f"加权均分 {value('avg')}，已修 {grades['earned']} 学分。"
                f"\n计绩点 {grades['credits']} 学分，计百分制均分 {grades['scoreCredits']} 学分。")
    if kind=="profile":
        missing = [profile_extract.FIELD_LABELS[k] for k in ("undergrad_school","major","grad_year","rank","rank_total","qualification","gpa") if not profile.get(k)]
        if not profile.get("cet6") and not profile.get("cet4"):
            missing.append("英语成绩")
        return rank_text(profile)+("\n建议补充："+"、".join(missing) if missing else "\n定位所需的基础档案已填写。")
    return {"bundle":bundle,"recommend":recommend,"policy":policy}[kind](turn,task,profile)

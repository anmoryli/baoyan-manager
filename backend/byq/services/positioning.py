"""投递优先级。固定资料按院系维护，动态资料来自通知爬虫写入的数据库。"""
import re
from urllib.parse import urlsplit

from .. import db
from . import conditions, notices

# 产品的保守投递策略。只限制推荐上限，学校没有公布这些排名分界。
TOP = {"清华大学", "北京大学"}
REACH = set("复旦大学 上海交通大学 浙江大学 南京大学 中国科学技术大学 中国人民大学 北京航空航天大学 哈尔滨工业大学 西安交通大学".split())
GUIDES = {
    ("清华大学", "计算机科学与技术系"): (
        "2026 年硕士推免按材料评分排序，综合考核入围人数为计划的 1.5 至 3 倍，另有上机考试。",
        "https://www.cs.tsinghua.edu.cn/__local/A/49/1A/0CB31DFF2FB69792CEFE44EF189_164EF4E6_17170.pdf"),
    ("北京大学", "计算机学院"): (
        "2026 年接收说明列出多种英语证明途径，逐项核对适用条件。",
        "https://cs.pku.edu.cn/info/1022/3936.htm"),
}
ORDER = ["优先核实", "冲刺", "待补资料", "低优先级", "暂缓"]


def available(n):
    # 名单、公示和往年无截止日期的旧简章都要离开报名池。
    title = n.get("title") or ""
    if re.search("拟录取|名单|公示|成绩查询|复试结果|入营结果|统考", title):
        return False
    if not n.get("apply_end"):
        year = str(n.get("year") or (n.get("published_at") or "")[:4])
        if not year.isdigit() or int(year) < int(notices.today()[:4]):
            return False
    return bool(n.get("school")) and notices.apply_status(n) != "已截止"


def history(n):
    # 校级来源常常混有多个院系，只取院系一致的推免记录。仅展示标题和出处。
    school, college = n["school"], n.get("college")
    if not college:
        return []
    sources = []
    guide = GUIDES.get((school, college))
    if guide:
        sources.append(dict(title=guide[0], url=guide[1], year=2026, school=school))
    rows = db.q("""SELECT school,title,url,year,published_at,fetched_at FROM notices
        WHERE school=? AND college=? AND is_aggregator=0 AND duplicate_of IS NULL
        AND year < ? AND (title LIKE '%推免%' OR title LIKE '%推荐免试%')
        AND (title LIKE '%拟录取%' OR title LIKE '%复试名单%' OR title LIKE '%考核办法%')
        ORDER BY year DESC, published_at DESC""",
        (school, college, n.get("year") or int(notices.today()[:4])))
    for row in rows:
        host = urlsplit(row["url"]).hostname or ""
        if not host.endswith(".edu.cn") or row["url"] in {s["url"] for s in sources}:
            continue
        sources.append(row)
        if len(sources) == 3:
            break
    return sources


def assess(p, n, comparison):
    school = n["school"]
    pct = conditions.profile_rank_percent(p)
    major = (p.get("major") or "").strip()
    target = " ".join(n.get(k) or "" for k in ("title", "college", "program"))
    aligned = bool(major and major in target)
    research = str(p.get("research") or "")
    awards = str(p.get("competitions") or "")
    # 只认有具体成果的自述，空白和否定描述不加分。
    paper = bool(re.search("已发表|已录用|第一作者|一作|授权专利|主持.*结题", research)
                 and not re.search("没有|未发表|未录用|无论文|非一作|尚未|计划", research))
    prize = bool(re.search("国赛|国家级|全国", awards) and re.search("一等|二等|金奖|银奖", awards)
                 and not re.search("没有|未获|目标|计划", awards))
    ranked = pct is not None and 0 < pct <= 100
    reasons = [f"专业排名前 {pct:.1f}%" if ranked else "需补有效专业排名",
               "专业名称匹配" if aligned else "需核对研究方向",
               "有科研成果线索" if paper else "缺少明确科研成果",
               "有全国竞赛获奖线索" if prize else "缺少全国竞赛高奖线索"]
    origin = p.get("undergrad_school")
    if origin:
        reasons.append(f"建议查{origin}同专业往届去向")
    if any(h["met"] is False for h in comparison["hard_conditions"]):
        tier, why = "暂缓", "存在未达标条件，先复核原文"
    elif not comparison["hard_conditions"] or any(h["met"] is None for h in comparison["hard_conditions"]):
        tier, why = "待补资料", "申请条件或档案信息待核实，暂不推荐"
    elif (school in TOP or school in REACH) and (not ranked or not major):
        tier, why = "低优先级", "高竞争院校需先补齐专业和排名"
    elif not ranked or not major:
        tier, why = "待补资料", "补齐专业和排名后重新定位"
    elif school in TOP or school in REACH:
        ceiling = 5 if school in TOP else 10
        tier = "冲刺" if pct <= ceiling and aligned and (paper or prize) else "低优先级"
        why = f"高竞争院校，按前 {ceiling}%、专业匹配且有成果才列入冲刺（软件策略）"
    elif aligned and pct <= 20 and (paper or prize or pct <= 5):
        tier, why = "优先核实", "优先查同专业往年入围情况和当年名额"
    else:
        tier, why = "待补资料", "需补充方向匹配或成果证据"
    return tier, "；".join(reasons + [why])

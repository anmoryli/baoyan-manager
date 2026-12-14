"""向指定数据目录写入演示数据（虚构学生“林知夏”的案例），供端到端检查与手册截图使用。

用法：python seed.py <数据目录>
"""
import json
import os
import sys
from pathlib import Path

data_dir = Path(sys.argv[1])
os.environ["BYQ_DATA_DIR"] = str(data_dir)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import pymupdf  # noqa: E402

from byq import config, db  # noqa: E402
from byq.app import create_app  # noqa: E402

app = create_app(start_services=False, auto_backup=False)

SAMPLES = data_dir / "seed-samples"
SAMPLES.mkdir(parents=True, exist_ok=True)


def make_pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="BYQCJK", fontfile=str(config.FONT_REGULAR))
        page.insert_textbox(pymupdf.Rect(60, 70, 535, 780), text, fontname="BYQCJK", fontsize=13)
    doc.subset_fonts()
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()
    return path


make_pdf(SAMPLES / "成绩单.pdf", [
    "示例大学 本科成绩单\n\n姓名：林知夏\n学院：计算机科学与技术学院\n专业：计算机科学与技术\n\n课程                学分   成绩\n高等数学            5.0    94\n线性代数            3.0    91\n数据结构与算法      4.0    96\n操作系统            4.0    93\n计算机网络          3.0    92\n数据库系统          3.0    95\n\n第 1 页 / 共 2 页",
    "示例大学 本科成绩单（续）\n\n课程                学分   成绩\n编译原理            3.0    90\n人工智能导论        3.0    97\n机器学习            3.0    95\n分布式系统          2.0    94\n\n专业排名：5 / 120\n平均学分绩点：3.86\n\n第 2 页 / 共 2 页",
])
make_pdf(SAMPLES / "排名证明.pdf", ["示例大学 计算机科学与技术学院\n\n成绩排名证明\n\n林知夏同学系我院计算机科学与技术专业 2023 级本科生，\n截至 2026 年 9 月，专业排名 5 / 120，位于前 4.2%。\n\n特此证明。\n\n（教务盖章）"])
make_pdf(SAMPLES / "个人陈述-示例大学.pdf", [
    "个人陈述\n\n申请学校：示例大学\n申请学院：计算机科学与技术学院\n申请方向：计算机科学与技术\n\n一、学习情况\n本人系示例大学计算机科学与技术专业 2023 级本科生，专业排名 5/120。\n\n二、科研经历\n2025 年起参与省级大学生创新训练项目“面向多核环境的分布式事务调度”，负责实验设计与实现。\n\n三、读研动机\n希望在数据库与分布式系统方向继续深入学习。\n\n四、未来规划\n硕士阶段计划在分布式存储一致性方向开展研究。",
])
make_pdf(SAMPLES / "英语成绩.pdf", ["全国大学英语六级考试成绩报告单\n\n姓名：林知夏\n笔试成绩：560 分\n\n全国大学英语四级考试成绩报告单\n\n姓名：林知夏\n笔试成绩：610 分"])
(SAMPLES / "获奖证书.png").write_bytes(b"")  # 占位，脚本会替换成真实图片

# 一条真实结构的通知（演示用）
src_id = "demo_src"
db.execute("DELETE FROM notice_revisions WHERE notice_id IN (SELECT id FROM notices WHERE source_id=?)", (src_id,))
db.execute("DELETE FROM notices WHERE source_id=?", (src_id,))
db.execute(
    """INSERT INTO sources(id, name, school, college, kind, region, tags, disciplines, list_url, config, is_builtin, enabled, last_checked_at, last_success_at, last_status, item_count)
       VALUES(?,?,?,?,?,?,?,?,?,?,0,1,?,?, 'ok', 6)
       ON CONFLICT(id) DO UPDATE SET name=excluded.name, last_checked_at=excluded.last_checked_at, last_success_at=excluded.last_success_at, last_status='ok'""",
    (src_id, "示例大学研究生招生网（演示数据）", "示例大学", "计算机科学与技术学院", "college", "上海", db.jdumps(["双一流"]), db.jdumps(["计算机科学与技术", "软件工程"]),
     "https://example.edu.cn/list", db.jdumps({}), db.now_iso(), db.now_iso()),
)
NOTICES = [
    {
        "title": "示例大学计算机科学与技术学院 2027 年接收推免生通知",
        "category": "预推免", "stage": "预推免", "program": "计算机科学与技术",
        "published": "2026-12-01", "start": "2026-12-05", "end": "2027-01-15", "note": "官网未注明",
        "conditions": ["申请者须为应届本科毕业生", "专业排名前 20%", "英语六级 425 分以上"],
        "materials": ["成绩单", "排名证明", "个人陈述", "两封专家推荐信", "英语成绩证明"],
        "text": "示例大学计算机科学与技术学院 2027 年接收推免生通知。\n一、申请条件\n1. 申请者须为应届本科毕业生。2. 专业排名前20%。3. 英语六级425分以上。\n二、申请材料\n1. 成绩单\n2. 排名证明\n3. 个人陈述\n4. 两封专家推荐信\n5. 英语成绩证明\n三、报名时间\n报名时间：2026年12月5日至2027年1月15日。\n四、申请方式\n请登录学院推免生报名系统在线填写并上传材料。",
    },
    {
        "title": "示例大学计算机科学与技术学院 2027 年优秀大学生夏令营通知",
        "category": "夏令营", "stage": "夏令营", "program": "计算机科学与技术",
        "published": "2026-12-05", "start": "2027-05-12", "end": "2027-06-15", "note": "",
        "conditions": ["专业排名前 15%", "英语四级 425 分以上"],
        "materials": ["成绩单", "个人陈述", "获奖证书"],
        "text": "示例大学计算机科学与技术学院 2027 年优秀大学生夏令营通知。\n申请条件：专业排名前15%，英语四级425分以上。\n申请材料：成绩单、个人陈述、获奖证书。\n报名时间：2027年5月12日至2027年6月15日17:00。",
    },
    {
        "title": "示例大学软件学院 2027 年接收推免生通知",
        "category": "预推免", "stage": "预推免", "program": "软件工程",
        "published": "2026-12-08", "start": "2026-12-10", "end": "2027-01-20", "note": "官网未注明",
        "conditions": ["专业排名前 25%"],
        "materials": ["成绩单", "个人陈述"],
        "text": "示例大学软件学院 2027 年接收推免生通知。申请条件：专业排名前25%。申请材料：成绩单、个人陈述。报名时间：2026年12月10日—2027年1月20日。",
    },
    {
        "title": "关于示例大学计算机科学与技术学院 2027 年接收推免生通知延期的公告",
        "category": "预推免", "stage": "预推免", "program": "计算机科学与技术",
        "published": "2026-12-10", "start": None, "end": "2027-01-22", "note": "官网未注明",
        "conditions": [], "materials": [],
        "text": "因报名人数较多，报名截止时间调整为2027年1月22日，其余要求不变。",
        "supersedes": 0, "change_flag": "延期",
    },
    {
        "title": "示例大学 2027 年推免生复试安排",
        "category": "复试", "stage": "复试", "program": "计算机科学与技术",
        "published": "2026-12-10", "start": None, "end": None, "note": "",
        "conditions": [], "materials": ["身份证", "学生证"],
        "text": "复试时间：2027年3月6日。复试形式：面试。",
    },
]
ids = []
for i, n in enumerate(NOTICES):
    nid = db.execute(
        """INSERT INTO notices(source_id, url, title, school, college, program, year, category, stage, region, disciplines, published_at,
           apply_start, apply_end, deadline_time_note, conditions, materials, entry_url, raw_text, summary, content_hash, fetched_at, is_aggregator, supersedes_id, change_flag)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
        (src_id, f"https://example.edu.cn/notice/{i + 1}", n["title"], "示例大学", "计算机科学与技术学院" if "软件学院" not in n["title"] else "软件学院", n["program"], 2027,
         n["category"], n["stage"], "上海", db.jdumps(["计算机科学与技术"]), n["published"], n["start"], n["end"], n["note"],
         db.jdumps(n["conditions"]), db.jdumps(n["materials"]), "https://example.edu.cn/apply", n["text"], n["text"][:120], f"hash{i}", db.now_iso(),
         ids[n["supersedes"]] if n.get("supersedes") is not None else None, n.get("change_flag", "")),
    )
    ids.append(nid)
db.execute(
    "INSERT INTO notice_revisions(notice_id, fetched_at, content_hash, title, diff, changes) VALUES(?,?,?,?,?,?)",
    (ids[0], db.now_iso(), "hash-new", NOTICES[0]["title"], "官方原文内容发生变化", db.jdumps({"apply_end": ["2027-01-15", "2027-01-22"]})),
)
# 重新计算“是否与保研相关”（基础库里的通知是在加入该标记之前抓取的）
from byq.services.notices import BAOYAN_KEYWORDS  # noqa: E402

for row in db.q("SELECT id, title, raw_text FROM notices"):
    rel = any(k in row["title"] for k in BAOYAN_KEYWORDS) or any(k in (row["raw_text"] or "")[:400] for k in ("推免", "保研", "夏令营", "预推免"))
    db.execute("UPDATE notices SET relevant=? WHERE id=?", (int(rel), row["id"]))

# 手册截图用：不写档案、不标记引导完成，由界面真实走一遍
if "--no-profile" in sys.argv:
    print(json.dumps({"data_dir": str(data_dir), "notices": ids, "samples": str(SAMPLES)}, ensure_ascii=False))
    raise SystemExit(0)

# 档案
for k, v in {
    "name": "林知夏", "undergrad_school": "示例大学", "major": "计算机科学与技术", "grade": "2023级", "grad_year": "2027届",
    "qualification": "已确定具备", "rank": "5", "rank_total": "120", "gpa": "3.86", "cet4": "610", "cet6": "560",
    "research": "参与省级大学生创新训练项目“面向多核环境的分布式事务调度”，负责实验设计与实现。",
    "competitions": "ACM 程序设计竞赛区域赛银奖；全国大学生数学建模竞赛省一等奖",
    "interests": "数据库、分布式系统", "region_pref": "上海、浙江", "email": "linzhixia@example.edu.cn", "phone": "13800000000",
}.items():
    db.execute(
        "INSERT INTO profile_fields(key, value, source, updated_at) VALUES(?,?, 'manual', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (k, v, db.now_iso()),
    )
db.set_setting("onboarding_done", True)
db.set_setting("profile_name", "林知夏")
from byq.services import tasks  # noqa: E402

tasks.ensure_default_tasks()
print(json.dumps({"data_dir": str(data_dir), "notices": ids, "samples": str(SAMPLES)}, ensure_ascii=False))

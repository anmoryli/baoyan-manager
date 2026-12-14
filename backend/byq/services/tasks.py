"""阶段任务清单（可调整）与首页“下一步”。"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from .. import db
from . import notices as notice_svc
from . import profile_extract

STAGE_META = [
    {"key": "本校推免资格准备", "desc": "先确认自己有没有推免资格、排名够不够用，再准备通用材料。"},
    {"key": "夏令营", "desc": "一般在 5–7 月报名，暑期考核。通过后可能直接获得预录取。"},
    {"key": "预推免", "desc": "一般在 8–9 月，是正式填报前最后一批机会，可以多校并行。"},
    {"key": "正式填报", "desc": "9 月下旬在研招网推免服务系统填报志愿，每个志愿有明确截止时间。", "official_url": "https://yz.chsi.com.cn/tm/", "official_label": "研招网推免服务系统（当年度官方入口）"},
    {"key": "复试", "desc": "学校通知复试后按要求参加，形式可能是笔试、面试或机试。"},
    {"key": "待录取确认", "desc": "收到待录取通知后须在规定时间内在系统中确认，逾期视为放弃。", "official_url": "https://yz.chsi.com.cn/tm/", "official_label": "研招网推免服务系统（确认待录取）"},
    {"key": "归档", "desc": "确认去向后记录结果、备份材料，归档其余申请。"},
]

DEFAULT_TASKS: dict[str, list[tuple[str, str]]] = {
    "本校推免资格准备": [
        ("了解本校推免政策与名额", "查看学校教务处或学院发布的推免实施细则。"),
        ("确认成绩排名与推免资格", "向学院教务确认排名、是否有资格、是否需要答辩。"),
        ("准备成绩单与排名证明", "到教务处或自助打印系统开具盖章版。"),
        ("准备英语成绩证明", "四六级成绩单扫描件，或雅思、托福成绩。"),
        ("整理科研与竞赛材料", "论文、专利、竞赛获奖证书、结题证明等。"),
        ("撰写个人陈述初稿", "一份通用稿，之后按学校要求改成专用稿。"),
        ("联系老师准备推荐信", "提前与任课老师或导师沟通，留出写作时间。"),
    ],
    "夏令营": [
        ("关注目标院校夏令营通知", "在“保研通知”里按地区、学科筛选。"),
        ("筛选并确定 3–5 所目标院校", "结合自身排名与地域偏好。"),
        ("逐校建立申请并准备材料", "从通知一键创建申请，清单会自动预填。"),
        ("提交夏令营申请", "注意各校截止时间，材料命名与格式按院方要求。"),
        ("准备夏令营考核", "复习专业基础、准备英文自我介绍。"),
    ],
    "预推免": [
        ("关注预推免通知", "8–9 月集中发布。"),
        ("补充与更新申请材料", "更新成绩排名、补充最新获奖。"),
        ("提交预推免申请", "多校并行，注意时间冲突。"),
        ("参加预推免考核", "提前确认考核形式与设备要求。"),
    ],
    "正式填报": [
        ("在推免服务系统填报志愿", "使用研招网推免服务系统，按系统要求填写。"),
        ("核对并提交志愿", "确认志愿顺序与截止时间。"),
    ],
    "复试": [
        ("确认复试时间与形式", "以学院通知为准。"),
        ("准备复试材料与设备", "身份证、学生证、成绩单原件；线上复试需调试摄像头与网络。"),
        ("参加复试", "提前 15 分钟到场或进入会议室。"),
    ],
    "待录取确认": [
        ("在系统中确认待录取通知", "务必在规定时间内确认，逾期视为放弃。"),
        ("告知导师与本校教务", "确认后按学校要求办理后续手续。"),
    ],
    "归档": [
        ("记录最终去向", "把确认录取的申请标记为“已确认”。"),
        ("整理与备份全部申请材料", "在“数据与隐私”里创建本地备份。"),
        ("归档其余申请", "把未采用的申请归档，保持列表清爽。"),
    ],
}


def ensure_default_tasks(force: bool = False) -> int:
    n = db.q1("SELECT COUNT(*) AS n FROM tasks")
    if n and n["n"] > 0 and not force:
        return 0
    added = 0
    order = 0
    for stage in STAGE_META:
        for title, desc in DEFAULT_TASKS.get(stage["key"], []):
            db.execute(
                "INSERT INTO tasks(stage, title, description, status, sort_order, is_custom, created_at) VALUES(?,?,?, 'todo', ?, 0, ?)",
                (stage["key"], title, desc, order, db.now_iso()),
            )
            order += 1
            added += 1
    return added


def skipped_stages() -> list[str]:
    return db.get_setting("skipped_stages", []) or []


def set_stage_skipped(stage: str, skipped: bool) -> list[str]:
    cur = skipped_stages()
    nxt = [s for s in cur if s != stage] if not skipped else list(dict.fromkeys([*cur, stage]))
    db.set_setting("skipped_stages", nxt)
    return nxt


def list_tasks() -> dict:
    rows = db.q("SELECT * FROM tasks ORDER BY sort_order, id")
    stages = []
    for meta in STAGE_META:
        items = [r for r in rows if r["stage"] == meta["key"]]
        for r in items:
            r["is_custom"] = bool(r["is_custom"])
        stages.append({**meta, "tasks": items, "total": len(items), "done": sum(1 for r in items if r["status"] == "done")})
    known = {m["key"] for m in STAGE_META}
    extra = [r for r in rows if r["stage"] not in known]
    if extra:
        stages.append({"key": "自定义阶段", "desc": "", "tasks": extra, "total": len(extra), "done": sum(1 for r in extra if r["status"] == "done")})
    return {"stages": stages, "total": len(rows), "done": sum(1 for r in rows if r["status"] == "done"), "skipped_stages": skipped_stages()}


def create_task(data: dict) -> dict:
    n = db.q1("SELECT COALESCE(MAX(sort_order), -1) AS m FROM tasks")
    tid = db.execute(
        "INSERT INTO tasks(stage, title, description, status, due_date, sort_order, is_custom, application_id, notice_id, link_url, created_at) VALUES(?,?,?,?,?,?,1,?,?,?,?)",
        (
            data.get("stage", "自定义阶段"), data.get("title", "新任务"), data.get("description", ""), data.get("status", "todo"),
            data.get("due_date"), (n["m"] if n else -1) + 1, data.get("application_id"), data.get("notice_id"), data.get("link_url", ""), db.now_iso(),
        ),
    )
    return db.q1("SELECT * FROM tasks WHERE id=?", (tid,)) or {}


def update_task(task_id: int, data: dict) -> dict:
    sets, params = [], []
    for f in ("stage", "title", "description", "status", "due_date", "sort_order", "link_url"):
        if f in data:
            sets.append(f"{f}=?")
            params.append(data[f])
    if sets:
        params.append(task_id)
        db.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", params)
    return db.q1("SELECT * FROM tasks WHERE id=?", (task_id,)) or {}


def delete_task(task_id: int) -> None:
    db.execute("DELETE FROM tasks WHERE id=?", (task_id,))


# ---------------------------------------------------------------- 首页下一步

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]


def friendly_day(date_str: str) -> str:
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
    except Exception:
        return date_str
    today = datetime.now().date()
    delta = (d - today).days
    if delta == 0:
        return "今天"
    if delta == 1:
        return "明天"
    if delta == 2:
        return "后天"
    if 0 < delta < 7:
        return f"周{WEEKDAYS[d.weekday()]}"
    return f"{d.month}月{d.day}日"


def days_left(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
    except Exception:
        return None
    return (d - datetime.now().date()).days


def next_steps() -> dict:
    cards: list[dict] = []
    if not profile_extract.is_profile_started():
        cards.append(
            {
                "id": "profile",
                "kind": "onboarding",
                "title": "先建立个人档案",
                "detail": "填写专业、排名和英语成绩，系统会据此推荐院校并预填申请字段。",
                "action": {"type": "open_profile"},
                "cta": "建立档案",
                "priority": 0,
            }
        )
    apps = db.q(
        """SELECT a.*, p.name AS program_name, c.name AS college_name, s.name AS school_name
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           WHERE a.archived=0 AND a.status IN ('准备中','已提交')"""
    )
    for a in apps:
        dl = days_left(a.get("deadline"))
        if dl is None or dl < 0 or dl > 21:
            continue
        missing = [r["label"] for r in db.q("SELECT label FROM application_items WHERE application_id=? AND required=1 AND version_id IS NULL", (a["id"],))]
        if missing:
            when = friendly_day(a["deadline"])
            more = f"等 {len(missing)} 项" if len(missing) > 1 else ""
            cards.append(
                {
                    "id": f"app-{a['id']}",
                    "kind": "deadline_missing",
                    "title": f"{a['college_name']}{when}报名截止，还缺{missing[0]}{more}",
                    "detail": f"{a['school_name']} · {a['program_name']} · {a['batch']}（{a['deadline']} 截止）",
                    "action": {"type": "open_application", "application_id": a["id"], "focus_item": missing[0]},
                    "cta": f"打开申请并补齐「{missing[0]}」",
                    "priority": 1 if dl <= 7 else 2,
                    "days_left": dl,
                }
            )
    # 临近的院方截止
    soon = db.q(
        "SELECT * FROM events WHERE done=0 AND is_official=1 AND starts_at >= ? AND starts_at <= ? ORDER BY starts_at LIMIT 6",
        (time.strftime("%Y-%m-%dT00:00"), (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%dT23:59")),
    )
    for e in soon:
        dl = days_left(e["starts_at"])
        if dl is None:
            continue
        cards.append(
            {
                "id": f"event-{e['id']}",
                "kind": "deadline",
                "title": f"{e['title']}：{friendly_day(e['starts_at'])}",
                "detail": f"{e['starts_at'][:16].replace('T', ' ')}" + ("（院方截止）" if e["is_official"] else "（个人计划）"),
                "action": {"type": "open_event", "event_id": e["id"], "application_id": e.get("application_id")},
                "cta": "查看日程",
                "priority": 1 if dl <= 2 else 3,
                "days_left": dl,
            }
        )
    # 官方改期影响
    for ch in notice_svc.changes_overview()[:3]:
        n = ch["notice"]
        if ch["applications"] or ch["events"]:
            cards.append(
                {
                    "id": f"change-{n['id']}",
                    "kind": "change",
                    "title": f"官方{n.get('change_flag') or '变更'}：{n['school']}{n['college']}通知有更新",
                    "detail": f"影响 {len(ch['applications'])} 个申请、{len(ch['events'])} 条提醒，点击查看并同步。",
                    "action": {"type": "open_change", "notice_id": n["id"]},
                    "cta": "查看受影响项",
                    "priority": 1,
                }
            )
    # 下一条任务
    skip = skipped_stages()
    tasks = [t for t in db.q("SELECT * FROM tasks WHERE status='todo' ORDER BY sort_order, id") if t["stage"] not in skip][:1]
    if tasks:
        t = tasks[0]
        cards.append(
            {
                "id": f"task-{t['id']}",
                "kind": "task",
                "title": f"任务清单：{t['title']}",
                "detail": f"阶段：{t['stage']}" + (f" · 建议完成：{friendly_day(t['due_date'])}" if t.get("due_date") else ""),
                "action": {"type": "open_tasks", "task_id": t["id"]},
                "cta": "打开任务清单",
                "priority": 4,
            }
        )
    if not cards:
        cards.append(
            {
                "id": "explore",
                "kind": "explore",
                "title": "去看看最新的保研通知",
                "detail": "按地区、学科和阶段筛选，收藏感兴趣的公告。",
                "action": {"type": "open_notices"},
                "cta": "浏览通知",
                "priority": 5,
            }
        )
    cards.sort(key=lambda c: (c["priority"], c.get("days_left", 99)))
    stats = {
        "applications": db.q1("SELECT COUNT(*) AS n FROM applications WHERE archived=0")["n"],
        "active_applications": db.q1("SELECT COUNT(*) AS n FROM applications WHERE archived=0 AND status IN ('准备中','已提交','已入营','复试中')")["n"],
        "materials": db.q1("SELECT COUNT(*) AS n FROM materials")["n"],
        "favorites": db.q1("SELECT COUNT(*) AS n FROM notices WHERE favorite=1")["n"],
        "notices": db.q1("SELECT COUNT(*) AS n FROM notices WHERE duplicate_of IS NULL AND is_aggregator=0")["n"],
        "tasks_done": db.q1("SELECT COUNT(*) AS n FROM tasks WHERE status='done'")["n"],
        "tasks_total": db.q1("SELECT COUNT(*) AS n FROM tasks")["n"],
    }
    return {"cards": cards[:6], "stats": stats}


def _unused() -> Any:
    return DEFAULT_TASKS

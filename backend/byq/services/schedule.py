"""保研日程：事件、月历、近期截止与单个申请的时间线。"""
from __future__ import annotations

import calendar
import time
from datetime import datetime
from typing import Any

from .. import db
from .notices import notice_dict

KINDS = ["报名开始", "报名截止", "提交材料", "笔试", "面试", "复试", "待录取确认", "个人计划"]
OFFICIAL_KINDS = {"报名开始", "报名截止", "提交材料", "笔试", "面试", "复试", "待录取确认"}


def event_dict(row: dict) -> dict:
    out = dict(row)
    out["is_official"] = bool(row.get("is_official"))
    out["done"] = bool(row.get("done"))
    out["remind_enabled"] = bool(row.get("remind_enabled"))
    out["remind_offsets"] = db.jloads(row.get("remind_offsets"), [])
    if row.get("application_id"):
        a = db.q1(
            """SELECT a.batch, a.status, p.name AS program_name, c.name AS college_name, s.name AS school_name
               FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
               WHERE a.id=?""",
            (row["application_id"],),
        )
        if a:
            out["application"] = a
    return out


def list_events(filters: dict) -> list[dict]:
    sql = "SELECT * FROM events WHERE 1=1"
    params: list[Any] = []
    if filters.get("application_id"):
        sql += " AND application_id=?"
        params.append(int(filters["application_id"]))
    if filters.get("from"):
        sql += " AND starts_at >= ?"
        params.append(filters["from"])
    if filters.get("to"):
        sql += " AND starts_at <= ?"
        params.append(filters["to"])
    if filters.get("include_done") in (None, False, "0", 0):
        sql += " AND done=0"
    sql += " ORDER BY starts_at ASC"
    return [event_dict(r) for r in db.q(sql, params)]


def create_event(data: dict) -> dict:
    kind = data.get("kind") or "个人计划"
    if kind not in KINDS:
        raise ValueError("未知的日程类型")
    starts = (data.get("starts_at") or "").replace(" ", "T")
    if len(starts) == 10:
        starts += "T09:00"
    if not starts:
        raise ValueError("必须填写时间")
    offsets = data.get("remind_offsets")
    if offsets is None:
        offsets = [1440, 60] if kind in OFFICIAL_KINDS else [60]
    eid = db.execute(
        """INSERT INTO events(application_id, notice_id, kind, title, starts_at, ends_at, is_official, done, remind_offsets,
           remind_enabled, source_url, note, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            data.get("application_id"), data.get("notice_id"), kind, data.get("title") or kind, starts, data.get("ends_at"),
            int(data.get("is_official", kind in OFFICIAL_KINDS)), int(bool(data.get("done"))), db.jdumps(offsets),
            int(data.get("remind_enabled", True)), data.get("source_url", ""), data.get("note", ""), db.now_iso(), db.now_iso(),
        ),
    )
    return event_dict(db.q1("SELECT * FROM events WHERE id=?", (eid,)) or {})


def update_event(event_id: int, data: dict) -> dict:
    row = db.q1("SELECT * FROM events WHERE id=?", (event_id,))
    if not row:
        raise LookupError("日程不存在")
    sets, params = [], []
    for f in ("application_id", "notice_id", "kind", "title", "starts_at", "ends_at", "is_official", "done", "remind_enabled", "source_url", "note"):
        if f in data:
            sets.append(f"{f}=?")
            params.append(int(data[f]) if f in ("is_official", "done", "remind_enabled") else data[f])
    if "remind_offsets" in data:
        sets.append("remind_offsets=?")
        params.append(db.jdumps(data["remind_offsets"]))
    if sets:
        sets.append("updated_at=?")
        params += [db.now_iso(), event_id]
        db.execute(f"UPDATE events SET {', '.join(sets)} WHERE id=?", params)
    if "starts_at" in data and data["starts_at"] != row["starts_at"]:
        # 改期后旧的待发提醒作废，按新时间重新计算
        db.execute("UPDATE reminder_logs SET status='skipped', error='日程已改期' WHERE event_id=? AND status IN ('pending','failed')", (event_id,))
    return event_dict(db.q1("SELECT * FROM events WHERE id=?", (event_id,)) or {})


def delete_event(event_id: int) -> None:
    db.execute("DELETE FROM reminder_logs WHERE event_id=?", (event_id,))
    db.execute("DELETE FROM events WHERE id=?", (event_id,))


def events_from_notice(notice_id: int, kinds: list[str] | None = None) -> list[dict]:
    row = db.q1("SELECT * FROM notices WHERE id=?", (notice_id,))
    if not row:
        raise LookupError("通知不存在")
    n = notice_dict(row)
    kinds = kinds or ["报名开始", "报名截止"]
    created = []
    base = f"{n['school']}{n['college']}".strip() or n["title"][:20]
    if "报名开始" in kinds and n.get("apply_start"):
        created.append(create_event({"notice_id": notice_id, "kind": "报名开始", "title": f"{base} 开始报名", "starts_at": n["apply_start"] + "T09:00", "is_official": True, "source_url": n["url"], "remind_offsets": [60]}))
    if "报名截止" in kinds and n.get("apply_end"):
        created.append(
            create_event(
                {
                    "notice_id": notice_id, "kind": "报名截止", "title": f"{base} 报名截止", "starts_at": n["apply_end"] + "T23:59",
                    "is_official": True, "source_url": n["url"], "remind_offsets": [1440, 60],
                    "note": "官网未注明具体时间，按当日 23:59 提醒" if n.get("deadline_time_note") else "",
                }
            )
        )
    return created


def month_view(year: int, month: int) -> dict:
    last = calendar.monthrange(year, month)[1]
    start = f"{year:04d}-{month:02d}-01T00:00"
    end = f"{year:04d}-{month:02d}-{last:02d}T23:59"
    events = list_events({"from": start, "to": end, "include_done": True})
    apps = db.q(
        """SELECT a.id, a.deadline, a.batch, p.name AS program_name, c.name AS college_name, s.name AS school_name
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           WHERE a.archived=0 AND a.deadline IS NOT NULL AND a.deadline >= ? AND a.deadline <= ?""",
        (f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last:02d}"),
    )
    days: dict[str, list[dict]] = {}
    for e in events:
        days.setdefault(e["starts_at"][:10], []).append({**e, "source": "event"})
    for a in apps:
        days.setdefault(a["deadline"][:10], []).append(
            {"id": f"app-{a['id']}", "kind": "申请截止", "title": f"{a['school_name']}{a['college_name']} {a['batch']}截止", "starts_at": a["deadline"] + "T23:59", "is_official": True, "done": False, "application_id": a["id"], "source": "application"}
        )
    return {"year": year, "month": month, "days": days, "first_weekday": calendar.monthrange(year, month)[0], "days_in_month": last}


def upcoming(limit: int = 12) -> list[dict]:
    rows = db.q("SELECT * FROM events WHERE done=0 AND starts_at >= ? ORDER BY starts_at LIMIT ?", (time.strftime("%Y-%m-%dT00:00"), limit))
    return [event_dict(r) for r in rows]


def _unused() -> Any:
    return datetime

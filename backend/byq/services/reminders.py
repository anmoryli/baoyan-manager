"""SMTP 邮件提醒：后台服务线程、发送记录、失败重试、去重与错过提醒。"""
from __future__ import annotations

import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from .. import config, db
from . import schedule

RETRY_BACKOFF = [60, 300, 900]
MAX_ATTEMPTS = 3
CHECK_INTERVAL = 20

_thread: threading.Thread | None = None
_stop = threading.Event()
_lock = threading.Lock()


# ---------------------------------------------------------------- 邮箱配置


def _keyring():
    import keyring

    return keyring


def get_mail_settings(include_secret: bool = False) -> dict:
    row = db.q1("SELECT * FROM mail_settings WHERE id=1") or {}
    out = dict(row)
    out["enabled"] = bool(row.get("enabled"))
    out["has_password"] = bool(get_password(row.get("username") or ""))
    if include_secret:
        out["password"] = get_password(row.get("username") or "") or ""
    return out


def get_password(username: str) -> str | None:
    if not username:
        return None
    try:
        return _keyring().get_password(config.KEYRING_SERVICE, f"smtp:{username}")
    except Exception:
        return None


def update_mail_settings(data: dict) -> dict:
    cur = get_mail_settings()
    username = data.get("username", cur.get("username", ""))
    if "password" in data and data["password"] is not None:
        try:
            if data["password"]:
                _keyring().set_password(config.KEYRING_SERVICE, f"smtp:{username}", data["password"])
            else:
                try:
                    _keyring().delete_password(config.KEYRING_SERVICE, f"smtp:{username}")
                except Exception:
                    pass
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"无法写入系统凭据存储：{e}") from e
    db.execute(
        """UPDATE mail_settings SET host=?, port=?, security=?, username=?, from_name=?, recipient=?, enabled=?, updated_at=? WHERE id=1""",
        (
            data.get("host", cur.get("host", "")), int(data.get("port", cur.get("port") or 465)), data.get("security", cur.get("security", "ssl")),
            username, data.get("from_name", cur.get("from_name", "")), data.get("recipient", cur.get("recipient", "")),
            int(bool(data.get("enabled", cur.get("enabled")))), db.now_iso(),
        ),
    )
    return get_mail_settings()


def mail_configured() -> bool:
    s = get_mail_settings()
    return bool(s.get("enabled") and s.get("host") and s.get("username") and s.get("has_password") and s.get("recipient"))


def send_mail(subject: str, body: str) -> None:
    s = get_mail_settings(include_secret=True)
    if not (s.get("host") and s.get("username") and s.get("password") and s.get("recipient")):
        raise RuntimeError("邮箱尚未配置完整（服务器、账号、授权码、收件人）")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((s.get("from_name") or "保研全流程管理", s["username"]))
    msg["To"] = s["recipient"]
    msg.set_content(body)
    host, port, sec = s["host"], int(s["port"] or 465), s.get("security") or "ssl"
    if sec == "ssl":
        # 先核对服务器证书，再发送邮箱授权码。
        server: Any = smtplib.SMTP_SSL(host, port, timeout=25, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(host, port, timeout=25)
    try:
        if sec == "starttls":
            server.starttls(context=ssl.create_default_context())
        server.login(s["username"], s["password"])
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except Exception:
            pass


# ---------------------------------------------------------------- 提醒计算


def _parse(dt: str) -> datetime | None:
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(dt, fmt)
        except Exception:
            continue
    return None


def _dedupe_key(event_id: int, offset: int, scheduled: datetime) -> str:
    return f"{event_id}:{offset}:{scheduled.strftime('%Y-%m-%dT%H:%M')}"


def _compose(event: dict, offset: int, scheduled: datetime) -> tuple[str, str]:
    when = event["starts_at"].replace("T", " ")
    lead = "即将到期" if offset >= 60 else f"{offset} 分钟后"
    subject = f"【保研提醒】{event['title']}（{when}）"
    lines = [
        f"你好，{db.get_setting('profile_name', '') or '同学'}：",
        "",
        f"这是一条保研日程提醒（{lead}）：",
        f"  事项：{event['title']}",
        f"  时间：{when}",
        f"  类型：{event['kind']}" + ("（院方截止时间）" if event.get("is_official") else "（个人计划）"),
    ]
    if event.get("source_url"):
        lines.append(f"  原文：{event['source_url']}")
    if event.get("note"):
        lines.append(f"  备注：{event['note']}")
    lines += ["", "—— 保研全流程管理", "（此邮件由本机提醒服务发送，可随时在“日程 → 邮件提醒”中关闭）"]
    return subject, "\n".join(lines)


def scan(force_send_missed: bool = False) -> dict:
    """扫描到期提醒。返回统计。force_send_missed=True 时把错过的也一并补发。"""
    now = datetime.now()
    last_check = db.get_setting("reminder_last_check")
    last_dt = _parse(last_check) if last_check else None
    stats = {"due": 0, "sent": 0, "failed": 0, "missed": 0, "skipped": 0}
    if not mail_configured():
        db.set_setting("reminder_last_check", db.now_iso())
        return stats
    events = db.q("SELECT * FROM events WHERE done=0 AND remind_enabled=1")
    for e in events:
        starts = _parse(e["starts_at"])
        if not starts:
            continue
        offsets = db.jloads(e.get("remind_offsets"), []) or []
        for off in offsets:
            try:
                off = int(off)
            except Exception:
                continue
            scheduled = starts - timedelta(minutes=off)
            if scheduled > now:
                continue
            key = _dedupe_key(e["id"], off, scheduled)
            log = db.q1("SELECT * FROM reminder_logs WHERE dedupe_key=?", (key,))
            if log and log["status"] in ("sent", "skipped", "missed"):
                if log["status"] == "missed" and force_send_missed:
                    pass
                else:
                    continue
            missed = bool(last_dt and scheduled < last_dt and (not log or log["status"] != "failed"))
            if missed and not force_send_missed:
                if not log:
                    db.execute(
                        "INSERT INTO reminder_logs(event_id, offset_minutes, scheduled_at, status, dedupe_key, created_at) VALUES(?,?,?, 'missed', ?, ?)",
                        (e["id"], off, scheduled.isoformat(timespec="minutes"), key, db.now_iso()),
                    )
                    stats["missed"] += 1
                continue
            if log and log["status"] == "failed":
                if log["attempts"] >= MAX_ATTEMPTS:
                    continue
                nxt = _parse(log.get("next_attempt_at") or "")
                if nxt and nxt > now:
                    continue
            if not log:
                lid = db.execute(
                    "INSERT INTO reminder_logs(event_id, offset_minutes, scheduled_at, status, dedupe_key, created_at) VALUES(?,?,?, 'pending', ?, ?)",
                    (e["id"], off, scheduled.isoformat(timespec="minutes"), key, db.now_iso()),
                )
            else:
                lid = log["id"]
            stats["due"] += 1
            ok, err = _deliver(lid, e, off, scheduled)
            stats["sent" if ok else "failed"] += 1
            _ = err
    # 失败重试
    for log in db.q("SELECT * FROM reminder_logs WHERE status='failed' AND attempts < ?", (MAX_ATTEMPTS,)):
        nxt = _parse(log.get("next_attempt_at") or "")
        if nxt and nxt > now:
            continue
        e = db.q1("SELECT * FROM events WHERE id=?", (log["event_id"],))
        if not e or e.get("done"):
            continue
        stats["due"] += 1
        ok, _ = _deliver(log["id"], e, log["offset_minutes"], _parse(log["scheduled_at"]) or now)
        stats["sent" if ok else "failed"] += 1
    db.set_setting("reminder_last_check", db.now_iso())
    db.set_setting("reminder_last_error", "")
    return stats


def _deliver(log_id: int, event: dict, offset: int, scheduled: datetime) -> tuple[bool, str]:
    subject, body = _compose(event, offset, scheduled)
    try:
        send_mail(subject, body)
        db.execute("UPDATE reminder_logs SET status='sent', sent_at=?, attempts=attempts+1, error='' WHERE id=?", (db.now_iso(), log_id))
        return True, ""
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        row = db.q1("SELECT attempts FROM reminder_logs WHERE id=?", (log_id,))
        attempts = (row["attempts"] if row else 0) + 1
        backoff = RETRY_BACKOFF[min(attempts - 1, len(RETRY_BACKOFF) - 1)]
        nxt = (datetime.now() + timedelta(seconds=backoff)).isoformat(timespec="minutes")
        db.execute(
            "UPDATE reminder_logs SET status='failed', attempts=?, error=?, next_attempt_at=? WHERE id=?",
            (attempts, err[:500], nxt if attempts < MAX_ATTEMPTS else None, log_id),
        )
        db.set_setting("reminder_last_error", err[:300])
        return False, err


def send_test() -> dict:
    import uuid

    key = f"test:{uuid.uuid4().hex[:12]}"
    try:
        send_mail("【保研全流程管理】测试邮件", "这是一封测试邮件，用于确认提醒邮箱配置正确。\n\n如果你收到它，说明提醒服务可以正常发信。")
        db.execute(
            "INSERT INTO reminder_logs(event_id, offset_minutes, scheduled_at, status, sent_at, attempts, dedupe_key, created_at) VALUES(0, 0, ?, 'sent', ?, 1, ?, ?)",
            (db.now_iso(), db.now_iso(), key, db.now_iso()),
        )
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        db.execute(
            "INSERT INTO reminder_logs(event_id, offset_minutes, scheduled_at, status, attempts, error, dedupe_key, created_at) VALUES(0, 0, ?, 'failed', 1, ?, ?, ?)",
            (db.now_iso(), err[:500], key, db.now_iso()),
        )
        return {"ok": False, "error": err}


def retry(log_id: int) -> dict:
    log = db.q1("SELECT * FROM reminder_logs WHERE id=?", (log_id,))
    if not log:
        raise LookupError("发送记录不存在")
    if log["event_id"] == 0:
        return send_test()
    e = db.q1("SELECT * FROM events WHERE id=?", (log["event_id"],))
    if not e:
        raise LookupError("对应日程已删除")
    db.execute("UPDATE reminder_logs SET attempts=0 WHERE id=?", (log_id,))
    ok, err = _deliver(log_id, e, log["offset_minutes"], _parse(log["scheduled_at"]) or datetime.now())
    return {"ok": ok, "error": err}


def logs(limit: int = 100) -> list[dict]:
    rows = db.q(
        """SELECT l.*, e.title AS event_title, e.starts_at AS event_starts, e.kind AS event_kind
           FROM reminder_logs l LEFT JOIN events e ON e.id=l.event_id ORDER BY l.id DESC LIMIT ?""",
        (limit,),
    )
    return rows


def missed() -> list[dict]:
    rows = db.q(
        """SELECT l.*, e.title AS event_title, e.starts_at AS event_starts
           FROM reminder_logs l LEFT JOIN events e ON e.id=l.event_id WHERE l.status='missed' ORDER BY l.scheduled_at DESC"""
    )
    for r in rows:
        r["event"] = schedule.event_dict(db.q1("SELECT * FROM events WHERE id=?", (r["event_id"],)) or {}) if r["event_id"] else None
    return rows


def send_missed(log_id: int | None = None) -> dict:
    rows = db.q("SELECT * FROM reminder_logs WHERE status='missed'" + (" AND id=?" if log_id else ""), (log_id,) if log_id else ())
    sent = failed = 0
    for log in rows:
        e = db.q1("SELECT * FROM events WHERE id=?", (log["event_id"],))
        if not e:
            continue
        ok, _ = _deliver(log["id"], e, log["offset_minutes"], _parse(log["scheduled_at"]) or datetime.now())
        sent += 1 if ok else 0
        failed += 0 if ok else 1
    return {"sent": sent, "failed": failed}


def dismiss_missed(log_id: int) -> None:
    db.execute("UPDATE reminder_logs SET status='skipped', error='用户已忽略' WHERE id=? AND status='missed'", (log_id,))


# ---------------------------------------------------------------- 服务线程


def service_state() -> str:
    return db.get_setting("reminder_service", "running")


def set_service_state(state: str) -> dict:
    if state not in ("running", "paused"):
        raise ValueError("状态必须是 running 或 paused")
    db.set_setting("reminder_service", state)
    return status()


def status() -> dict:
    s = get_mail_settings()
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) AS n FROM reminder_logs GROUP BY status")}
    return {
        "running": service_state() == "running" and _thread is not None and _thread.is_alive(),
        "state": service_state(),
        "thread_alive": bool(_thread and _thread.is_alive()),
        "last_check_at": db.get_setting("reminder_last_check"),
        "last_error": db.get_setting("reminder_last_error", ""),
        "mail_configured": mail_configured(),
        "mail_enabled": bool(s.get("enabled")),
        "recipient": s.get("recipient", ""),
        "missed_count": counts.get("missed", 0),
        "failed_count": counts.get("failed", 0),
        "sent_count": counts.get("sent", 0),
        "pending_count": counts.get("pending", 0),
        "check_interval": CHECK_INTERVAL,
    }


def _loop() -> None:
    from . import devices
    while not _stop.is_set():
        try:
            if devices.allowed() and service_state() == "running":
                scan()
        except Exception as e:  # noqa: BLE001
            db.set_setting("reminder_last_error", f"{type(e).__name__}: {e}"[:300])
        _stop.wait(CHECK_INTERVAL)


def start_service() -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="byq-reminders", daemon=True)
        _thread.start()


def stop_service() -> None:
    _stop.set()


def _unused() -> Any:
    return time

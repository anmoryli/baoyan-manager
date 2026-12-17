"""学生邮箱登录。验证码只用一次，切换设备时沿用用户编号。"""
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage

from flask import current_app, jsonify

from ..db import get_db, transaction
from ..netutil import client_ip
from ..timeutil import utc_now_iso
from .auth import hash_token
from .errors import ApiError


def _digest(value):
    return hmac.new(current_app.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def _email(data):
    addr = data.get("email") if isinstance(data, dict) else None
    if not isinstance(addr, str) or len(addr) > 254 or not re.fullmatch(
        r"[a-zA-Z0-9_+.-]{1,64}@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", addr
    ):
        raise ApiError("invalid_email")
    return addr.lower()


def mail_account():
    # 生产环境由容器挂载密钥，Windows 本机用系统凭据管理器。
    sender = os.environ.get("BYQ_SMTP_USER", "")
    if os.name == "nt":
        import keyring
        service = "baoyan-quanliucheng"
        sender = sender or keyring.get_password(service, "ops-smtp-user")
        password = sender and keyring.get_password(service, "smtp:" + sender)
    else:
        password = sender and Path("/run/secrets/smtp_password").read_text("utf8").strip()
    if not password:
        raise ApiError("mail_unconfigured", 503)
    return sender, password


def deliver(addr, code):
    sender, password = mail_account()
    message = EmailMessage()
    message["From"], message["To"] = sender, addr
    message["Subject"] = "保研全流程管理 · 登录验证码"
    message.set_content(f"你的验证码是 {code}，5 分钟内有效。请勿转发。若非本人操作，请忽略此邮件。")
    with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=12, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, password)
        smtp.send_message(message)


def send_code(data):
    addr = _email(data)
    key, ip = _digest("mail:" + addr), _digest("ip:" + client_ip())
    now = int(time.time())
    code = f"{secrets.randbelow(1000000):06d}"
    digest = _digest(f"{key}:{now}:{code}")
    db = get_db()
    # 多个进程共用发送记录。先占名额，发邮件时释放数据库写锁。
    with transaction(db):
        db.execute("DELETE FROM email_sends WHERE issued<=?", (now - 3600,))
        db.execute("DELETE FROM email_codes WHERE issued<=?", (now - 300,))
        count, latest = db.execute("SELECT count(*),max(issued) FROM email_sends WHERE email_key=?", (key,)).fetchone()
        if count >= 5 or (latest is not None and now - latest < 60) or db.execute(
            "SELECT count(*) FROM email_sends WHERE ip_key=?", (ip,)
        ).fetchone()[0] >= 30:
            raise ApiError("rate_limited", 429)
        db.execute("INSERT INTO email_sends VALUES(?,?,?)", (ip, key, now))
        db.execute("INSERT OR REPLACE INTO email_codes(email_key,digest,issued) VALUES(?,?,?)",
                   (key, digest, now))
    try:
        deliver(addr, code)
    except (OSError, ImportError) as exc:
        current_app.logger.error("验证码邮件发送失败 %s", type(exc).__name__)
        raise ApiError("mail_failed", 503) from None
    db.execute("UPDATE email_codes SET delivered=1 WHERE email_key=? AND digest=?", (key, digest))
    return jsonify(ok=True)


def login(data, token):
    key = _digest("mail:" + _email(data))
    cid, code = data.get("client_id"), data.get("code")
    if not isinstance(cid, str) or not re.fullmatch("[0-9a-f]{32}", cid):
        raise ApiError("invalid_client")
    if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
        raise ApiError("invalid_code", 401)
    db = get_db()
    with transaction(db):
        row = db.execute("SELECT * FROM email_codes WHERE email_key=?", (key,)).fetchone()
        if not row or not row["delivered"] or row["attempts"] >= 5 or time.time() >= row["issued"] + 300:
            raise ApiError("invalid_code", 401)
        expected = _digest(f"{key}:{row['issued']}:{code}")
        if not hmac.compare_digest(row["digest"], expected):
            # 先提交失败次数，再向客户端报错。
            db.execute("UPDATE email_codes SET attempts=attempts+1 WHERE email_key=?", (key,))
        else:
            db.execute("DELETE FROM email_codes WHERE email_key=?", (key,))
            account = db.execute("SELECT * FROM users WHERE email_key=?", (key,)).fetchone()
            device = db.execute("SELECT * FROM users WHERE client_id=?", (cid,)).fetchone()
            if device and device["email_key"] != key:
                # 旧版匿名设备首次绑定需要原设备令牌，禁止靠设备编号认领数据。
                if account or device["email_key"] or not hmac.compare_digest(device["token_hash"], hash_token(token)):
                    return jsonify(error="account_conflict"), 409
                account = device
            raw = secrets.token_hex(32)
            now = utc_now_iso()
            if account:
                uid = account["user_id"]
                db.execute("""UPDATE users SET client_id=?,email_key=?,token_hash=?,token_rotated_at=?,
                           last_seen_at=? WHERE user_id=?""", (cid, key, hash_token(raw), now, now, uid))
            else:
                uid = "u_" + secrets.token_hex(8)
                db.execute("""INSERT INTO users(user_id,client_id,email_key,token_hash,first_seen_at,last_seen_at)
                           VALUES(?,?,?,?,?,?)""", (uid, cid, key, hash_token(raw), now, now))
            return jsonify(user_id=uid, token=raw)
    raise ApiError("invalid_code", 401)

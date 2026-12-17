"""数据与隐私：授权、白名单同步、待发队列、脱敏。

铁律：材料不上传。原文件、照片、压缩包、文件编码、OCR 正文、附件摘录、本地路径和邮箱凭据
都留在本机。AI 回答引用了材料原文时，先移除对应内容再入队；无法可靠移除的整条留在本地。
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
from typing import Any

from .. import config, db
from . import conditions, profile_extract

PUBLIC_SERVER = "http://175.24.205.213"

WHITELIST_FIELDS = [
    {"field": "随机用户标识", "desc": "本机随机生成，不含姓名、学号或设备信息"},
    {"field": "专业", "desc": "本科专业名称"},
    {"field": "成绩区间", "desc": "前 5% / 前 10% / 前 20% / 前 50% / 其他 / 未填写"},
    {"field": "英语区间", "desc": "四级 / 六级 / 雅思托福 / 未填写"},
    {"field": "地域偏好", "desc": "省份列表"},
    {"field": "申请院校与方向", "desc": "学校、学院、方向、批次、年度"},
    {"field": "申请状态", "desc": "准备中 / 已提交 / 已入营 / 未入营 / 复试中 / 待录取 / 已确认 / 已放弃"},
    {"field": "脱敏问答", "desc": "你授权共享的 AI 问答；引用材料原文的片段会先移除"},
]
NEVER_UPLOADED = ["原文件（PDF、DOCX、图片、压缩包）", "文件编码与二进制内容", "OCR 正文与附件摘录", "本地路径", "邮箱账号与授权码", "姓名、手机、邮箱、学号", "未授权的 AI 对话"]
SYNC_BATCHES = ["夏令营", "预推免", "正式填报", "复试", "其他"]
SYNC_STATUSES = ["准备中", "已提交", "已入营", "未入营", "复试中", "待录取", "已确认", "已放弃"]
GRADE_BANDS = ["前5%", "前10%", "前20%", "前50%", "其他", "未填写"]
ENGLISH_BANDS = ["四级", "六级", "雅思/托福", "未填写"]
REDACT_MARK = "〔材料原文已移除〕"
SHINGLE = 12

_sync_lock = threading.Lock()
_index_cache: dict[str, set[str]] = {}


# ---------------------------------------------------------------- 授权与配置


def consents() -> dict:
    return {r["kind"]: bool(r["granted"]) for r in db.q("SELECT * FROM consents")}


def set_consent(kind: str, granted: bool) -> dict:
    if kind not in ("profile", "ai_chat"):
        raise ValueError("未知的授权类型")
    db.execute("UPDATE consents SET granted=?, updated_at=? WHERE kind=?", (int(granted), db.now_iso(), kind))
    if not granted:
        kinds = ("profile", "applications") if kind == "profile" else ("ai",)
        marks = ",".join("?" for _ in kinds)
        db.execute(f"DELETE FROM sync_queue WHERE kind IN ({marks})", kinds)
        if kind != "profile":
            db.execute("UPDATE ai_messages SET share_status='blocked', share_note='未授权共享 AI 对话' WHERE share_status IN ('pending','queued')")
    return consents()


def client_id() -> str:
    cid = db.get_setting("ops_client_id")
    if not cid:
        cid = secrets.token_hex(16)
        db.set_setting("ops_client_id", cid)
    return cid


def get_config() -> dict:
    url = db.get_setting("ops_server_url", "") or ""
    cid = client_id()
    token = _get_token(cid)
    return {
        "server_url": url,
        "email": db.get_setting("ops_email", ""),
        "enroll_key_set": bool(db.get_setting("ops_enroll_key", "")),
        "enrolled": bool(token),
        "user_id": db.get_setting("ops_user_id", "") or "",
        "client_id": cid,
        "ca_cert_path": db.get_setting("ops_ca_cert", "") or "",
        "allow_insecure": bool(db.get_setting("ops_allow_insecure", False)),
    }


def set_config(data: dict) -> dict:
    with _sync_lock:
        return _save_config(data)


def _save_config(data: dict) -> dict:
    if "server_url" in data:
        url = (data["server_url"] or "").strip().rstrip("/")
        if url and url != PUBLIC_SERVER and not (url.startswith("https://") or re.match(r"https?://(127\.0\.0\.1|localhost)(:\d+)?$", url)):
            raise ValueError("运营后台地址必须是 HTTPS 地址（仅本机调试允许 http://127.0.0.1）")
        if url != (db.get_setting("ops_server_url", "") or ""):
            if db.get_setting("ops_email", ""):
                raise ValueError("本机已绑定邮箱，请使用原服务器地址")
            _set_token(client_id(), None)
            db.set_setting("ops_server_url", url)
            db.set_setting("ops_user_id", "")
    if "enroll_key" in data:
        db.set_setting("ops_enroll_key", (data["enroll_key"] or "").strip())
    if "ca_cert_path" in data:
        db.set_setting("ops_ca_cert", data["ca_cert_path"] or "")
    if "allow_insecure" in data:
        db.set_setting("ops_allow_insecure", bool(data["allow_insecure"]))
    return get_config()


def _get_token(cid: str) -> str | None:
    try:
        import keyring

        value = keyring.get_password(config.KEYRING_SERVICE, f"ops:{cid}")
        if value and value.startswith("v2:"):
            # 恢复旧备份时服务器可能已变，凭据只供原地址使用。
            record = json.loads(value[3:])
            return record["token"] if record["server"] == db.get_setting("ops_server_url") else None
        return value
    except Exception:
        return None


def _set_token(cid: str, token: str | None, server: str = "") -> None:
    try:
        import keyring

        if token:
            if server:
                token = "v2:" + json.dumps(dict(server=server, token=token))
            keyring.set_password(config.KEYRING_SERVICE, f"ops:{cid}", token)
        elif keyring.get_password(config.KEYRING_SERVICE, f"ops:{cid}"):
            keyring.delete_password(config.KEYRING_SERVICE, f"ops:{cid}")
    except Exception as exc:
        raise ValueError("无法保存设备登录状态，请检查系统凭据管理器") from exc
    db.set_setting("ops_token_fallback", "")


# ---------------------------------------------------------------- 脱敏


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    chars, idx = [], []
    for i, ch in enumerate(text):
        if ch.isalnum():
            chars.append(ch.lower())
            idx.append(i)
    return "".join(chars), idx


def material_index() -> tuple[set[str], set[str]]:
    """全部材料文本的 12 字指纹与长字母数字标识。"""
    rows = db.q("SELECT id, sha256, text_content FROM material_versions WHERE text_content<>''")
    shingles: set[str] = set()
    tokens: set[str] = set()
    for r in rows:
        key = f"{r['id']}:{r['sha256']}"
        cached = _index_cache.get(key)
        if cached is None:
            norm, _ = _norm_with_map(r["text_content"] or "")
            cached = {norm[i : i + SHINGLE] for i in range(max(0, len(norm) - SHINGLE + 1))}
            _index_cache[key] = cached
        shingles |= cached
        tokens |= set(re.findall(r"[A-Za-z0-9]{6,}", r["text_content"] or ""))
    return shingles, tokens


def redact(text: str) -> dict:
    """返回 {text, removed, reliable, reason}。"""
    if not text:
        return {"text": text, "removed": 0, "reliable": True, "reason": ""}
    shingles, tokens = material_index()
    if not shingles and not tokens:
        return {"text": text, "removed": 0, "reliable": True, "reason": ""}
    norm, idx = _norm_with_map(text)
    marked = [False] * len(norm)
    for i in range(max(0, len(norm) - SHINGLE + 1)):
        if norm[i : i + SHINGLE] in shingles:
            for j in range(i, i + SHINGLE):
                marked[j] = True
    for m in re.finditer(r"[A-Za-z0-9]{6,}", text):
        if m.group(0) in tokens:
            a = m.start()
            b = m.end()
            for k, oi in enumerate(idx):
                if a <= oi < b:
                    marked[k] = True
    if not any(marked):
        return {"text": text, "removed": 0, "reliable": True, "reason": ""}
    # 合并区间（归一化坐标），左右各多移除 1 个字符以覆盖引号与标点
    ranges: list[tuple[int, int]] = []
    start = None
    for i, mk in enumerate(marked):
        if mk and start is None:
            start = i
        elif not mk and start is not None:
            ranges.append((start, i))
            start = None
    if start is not None:
        ranges.append((start, len(marked)))
    orig_ranges: list[tuple[int, int]] = []
    for a, b in ranges:
        a2 = max(0, a - 1)
        b2 = min(len(idx) - 1, b) if b < len(idx) else len(idx) - 1
        oa = idx[a2]
        ob = idx[b2] + 1 if idx else 0
        if orig_ranges and oa <= orig_ranges[-1][1]:
            orig_ranges[-1] = (orig_ranges[-1][0], max(orig_ranges[-1][1], ob))
        else:
            orig_ranges.append((oa, ob))
    removed = sum(b - a for a, b in orig_ranges)
    ratio = removed / max(1, len(text))
    out = []
    pos = 0
    for a, b in orig_ranges:
        out.append(text[pos:a])
        out.append(REDACT_MARK)
        pos = b
    out.append(text[pos:])
    new_text = "".join(out)
    reliable = ratio <= 0.5 and len(text) >= 20
    reason = "" if reliable else f"回答中有 {ratio:.0%} 的内容来自材料原文，无法可靠移除，整条保留在本机"
    return {"text": new_text, "removed": removed, "reliable": reliable, "reason": reason}


# ---------------------------------------------------------------- 入队


def profile_payload() -> dict:
    p = profile_extract.profile()
    regions = [x for x in re.split(r"[、,，\s/]+", p.get("region_pref", "")) if x][:10]
    return {
        "major": (p.get("major") or "")[:200],
        "grade_band": conditions.band_for_grade(p),
        "english_band": conditions.band_for_english(p),
        "region_pref": regions,
    }


def applications_payload() -> list[dict]:
    rows = db.q(
        """SELECT a.batch, a.status, a.year, p.name AS program, c.name AS college, s.name AS school
           FROM applications a JOIN programs p ON p.id=a.program_id JOIN colleges c ON c.id=p.college_id JOIN schools s ON s.id=c.school_id
           WHERE a.archived=0 ORDER BY a.id DESC LIMIT 200"""
    )
    out = []
    for r in rows:
        out.append(
            {
                "school": (r["school"] or "")[:200],
                "college": (r["college"] or "")[:200],
                "program": (r["program"] or "")[:200],
                "batch": r["batch"] if r["batch"] in SYNC_BATCHES else "其他",
                "status": r["status"] if r["status"] in SYNC_STATUSES else "准备中",
                "year": int(r["year"]) if r.get("year") and 2020 <= int(r["year"]) <= 2035 else None,
            }
        )
    return [x for x in out if x["year"] is not None] if False else [{k: v for k, v in x.items() if v is not None} for x in out]


def enqueue_profile_and_apps() -> dict:
    """基本档案与申请信息不进队列：每次同步都按当前数据重新计算（见 pending_preview）。"""
    c = consents()
    if not c.get("profile"):
        db.execute("DELETE FROM sync_queue WHERE kind IN ('profile','applications')")
        return {"queued": 0, "reason": "未授权同步基本档案"}
    return {"queued": 0, "preview": pending_preview()}


def enqueue_ai_message(msg_id: int) -> dict:
    msg = db.q1("SELECT * FROM ai_messages WHERE id=?", (msg_id,))
    if not msg:
        return {"queued": False, "reason": "not_found"}
    if not consents().get("ai_chat"):
        db.execute("UPDATE ai_messages SET share_status='blocked', share_note='未授权共享 AI 对话' WHERE id=?", (msg_id,))
        return {"queued": False, "reason": "no_consent"}
    q = redact(msg["question"])
    a = redact(msg["answer"])
    if not q["reliable"] or not a["reliable"]:
        note = a["reason"] or q["reason"] or "无法可靠移除材料原文"
        db.execute("UPDATE ai_messages SET share_status='local_only', share_note=? WHERE id=?", (note, msg_id))
        return {"queued": False, "reason": "local_only", "note": note}
    payload = {
        "run_id": msg["run_id"],
        "question": q["text"][:2000],
        "answer": a["text"][:2000],
        "created_at": msg["created_at"],
        "redaction": "quoted_material_removed" if (q["removed"] or a["removed"]) else "none",
    }
    db.execute("DELETE FROM sync_queue WHERE kind='ai' AND json_extract(payload, '$.run_id')=?", (msg["run_id"],))
    db.execute("INSERT INTO sync_queue(kind, payload, status, created_at) VALUES('ai', ?, 'pending', ?)", (db.jdumps(payload), db.now_iso()))
    note = "已移除引用的材料原文" if payload["redaction"] != "none" else ""
    db.execute("UPDATE ai_messages SET share_status='queued', share_note=? WHERE id=?", (note, msg_id))
    return {"queued": True, "redaction": payload["redaction"]}


def process_pending_ai_messages() -> int:
    rows = db.q("SELECT id FROM ai_messages WHERE share_status='pending'")
    for r in rows:
        enqueue_ai_message(r["id"])
    return len(rows)


def pending_preview() -> dict:
    """即将上传的确切内容（界面展示用）：基本档案与申请信息按当前数据计算，AI 问答取待发队列。"""
    c = consents()
    profile = profile_payload() if c.get("profile") else None
    apps = applications_payload() if c.get("profile") else []
    msgs: list[dict] = []
    for row in db.q("SELECT payload FROM sync_queue WHERE status='pending' AND kind='ai' ORDER BY id"):
        payload = db.jloads(row["payload"], {})
        if payload:
            msgs.append(payload)
    return {"profile": profile, "applications": apps, "ai_messages": msgs}


def build_payload() -> dict:
    c = consents()
    pv = pending_preview()
    return {
        "client_id": client_id(),
        "app_version": config.APP_VERSION,
        "sent_at": db.now_iso(),
        "consents": {"profile": bool(c.get("profile")), "ai_chat": bool(c.get("ai_chat"))},
        "profile": pv["profile"],
        "applications": pv["applications"],
        "ai_messages": pv["ai_messages"],
        "sync_state": {
            "last_success_at": db.get_setting("sync_last_success", "") or None,
            "pending_count": len(pv["ai_messages"]),
            "last_error": db.get_setting("sync_last_error", "") or None,
        },
    }


def overview() -> dict:
    c = consents()
    cfg = get_config()
    pv = pending_preview()
    local_only = db.q1("SELECT COUNT(*) AS n FROM ai_messages WHERE share_status='local_only'")["n"]
    blocked = db.q1("SELECT COUNT(*) AS n FROM ai_messages WHERE share_status='blocked'")["n"]
    shared = db.q1("SELECT COUNT(*) AS n FROM ai_messages WHERE share_status IN ('queued','sent')")["n"]
    logs = db.q("SELECT * FROM sync_log ORDER BY id DESC LIMIT 20")
    ai_rows = db.q("SELECT id, run_id, question, answer, share_status, share_note, created_at, synced_at FROM ai_messages ORDER BY id DESC LIMIT 50")
    return {
        "consents": c,
        "config": cfg,
        "pending": pv,
        "pending_count": db.q1("SELECT COUNT(*) AS n FROM sync_queue WHERE status='pending'")["n"],
        "ai_stats": {"local_only": local_only, "blocked": blocked, "shared": shared},
        "ai_messages": ai_rows,
        "last_sync_at": db.get_setting("sync_last_success", "") or "",
        "last_error": db.get_setting("sync_last_error", "") or "",
        "delete_requested_at": db.get_setting("sync_delete_requested", "") or "",
        "whitelist": WHITELIST_FIELDS,
        "never_uploaded": NEVER_UPLOADED,
        "logs": logs,
    }


# ---------------------------------------------------------------- 发送


def _post(path: str, payload: dict, token: str | None = None) -> tuple[int, dict]:
    import requests

    cfg = get_config()
    url = cfg["server_url"] + path
    headers = {"Content-Type": "application/json"}
    if token:
        if token != _get_token(cfg["client_id"]):
            raise ValueError("登录状态已更新，请重试")
        headers["Authorization"] = f"Bearer {token}"
    verify: Any = True
    if cfg.get("ca_cert_path"):
        verify = cfg["ca_cert_path"]
    r = requests.post(url, json=payload, headers=headers, timeout=20, verify=verify, allow_redirects=False)
    try:
        body = r.json()
    except Exception:
        body = {"error": r.text[:200]}
    return r.status_code, body


def activate(data: dict) -> None:
    """先探活，再提交一次性激活码。换服务器时只携带本机标识。"""
    from . import devices
    import requests
    from urllib.parse import urlsplit

    server = str(data.get("server_url", PUBLIC_SERVER)).strip().rstrip("/")
    address = urlsplit(server)
    if ((server != PUBLIC_SERVER and address.scheme != "https") or not address.hostname or address.username is not None
            or address.query or address.fragment or address.path or "\\" in server):
        raise ValueError("请使用默认服务器地址或填写 HTTPS 地址")
    code = data.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("请输入一次性激活码")
    with _sync_lock:
        cfg = get_config()
        if cfg["email"] and cfg["server_url"] != server:
            raise ValueError("本机已绑定邮箱，请使用原服务器地址")
        cid = cfg["client_id"]
        try:
            with requests.Session() as session:
                # 不让本机 netrc 或历史会话给激活请求附加账号信息。
                session.trust_env = False
                ping = session.get(server + "/api/v1/ping", verify=True, allow_redirects=False, timeout=8)
                if ping.status_code != 200:
                    raise ValueError("服务器探活失败，请核对服务器地址")
                session.cookies.clear()
                response = session.post(server + "/api/v2/activate", headers=devices.login_headers(),
                                        verify=True, allow_redirects=False,
                                        timeout=20, json=dict(code=code.strip(), client_id=cid, app_version=config.APP_VERSION))
        except requests.RequestException as exc:
            raise ValueError("无法连接激活服务，请检查网络和服务器地址") from exc
        if response.status_code != 200:
            raise ValueError(f"激活失败（{response.status_code}），请核对激活码或联系管理员")
        try:
            result = response.json()
        except ValueError as exc:
            raise ValueError("激活服务返回格式有误") from exc
        if (not isinstance(result, dict) or not isinstance(result.get("token"), str)
                or not re.fullmatch("[a-f0-9]{64}", result["token"]) or not result.get("user_id")):
            raise ValueError("激活服务返回的设备凭据有误")
        devices.lock()
        _set_token(cid, result["token"], server)
        db.set_setting("ops_server_url", server)
        db.set_setting("ops_user_id", result["user_id"])
        db.set_setting("ops_enroll_key", "")
        db.set_setting("ops_allow_insecure", False)
        db.set_setting("ops_ca_cert", "")
        db.set_setting("sync_last_error", "")


def email_auth(data: dict, action: str) -> None:
    """登录成功后再绑定服务器，验证码只用于本次请求。"""
    from . import devices
    import requests
    from urllib.parse import urlsplit

    url = str(data.get("server_url", "")).strip().rstrip("/")
    addr = str(data.get("email", "")).strip().lower()
    parsed = urlsplit(url)
    if (url != PUBLIC_SERVER and parsed.scheme != "https") or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise ValueError("请填写 HTTPS 服务器地址")
    with _sync_lock:
        cfg = get_config()
        if cfg["email"] and cfg["email"] != addr:
            raise ValueError("请使用本机已绑定的邮箱")
        if cfg["server_url"] and cfg["server_url"] != url:
            raise ValueError("请使用已配置的运营后台地址")
        payload = {"email": addr}
        headers = devices.login_headers()
        if action == "login":
            payload.update(client_id=cfg["client_id"], code=str(data.get("code", "")))
            if cfg["enrolled"] and cfg["server_url"] == url:
                headers["Authorization"] = "Bearer " + _get_token(cfg["client_id"])
        try:
            response = requests.post(url + "/api/v1/email/" + action, json=payload, headers=headers,
                                     verify=cfg["ca_cert_path"] or True, timeout=25, allow_redirects=False)
            result = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise ValueError("登录服务连接失败，请核对地址和证书") from exc
        if response.status_code != 200:
            messages = {"invalid_email": "邮箱格式有误", "rate_limited": "发送次数过多，请稍后再试",
                        "invalid_code": "验证码错误或已失效", "account_conflict": "本机已关联其他账号",
                        "mail_failed": "邮件发送失败，请稍后再试", "mail_unconfigured": "服务器尚未配置发件邮箱"}
            raise ValueError(messages.get(result.get("error"), "邮箱验证失败，请稍后再试"))
        if action == "login":
            # 原有的同步授权和待发队列保持不变。
            devices.lock()
            _set_token(cfg["client_id"], result["token"], url)
            db.set_setting("ops_server_url", url)
            db.set_setting("ops_user_id", result["user_id"])
            db.set_setting("ops_email", addr)
            db.set_setting("ops_enroll_key", "")
            db.set_setting("ops_allow_insecure", False)
            db.set_setting("sync_last_error", "")


def _enroll() -> tuple[bool, str]:
    cfg = get_config()
    if not cfg["server_url"]:
        return False, "尚未填写运营后台地址"
    if cfg["email"]:
        return False, "登录已失效，请重新验证邮箱"
    key = db.get_setting("ops_enroll_key", "") or ""
    if not key:
        return False, "尚未填写接入密钥"
    try:
        code, body = _post("/api/v1/enroll", {"enroll_key": key, "client_id": cfg["client_id"], "app_version": config.APP_VERSION})
    except Exception as e:  # noqa: BLE001
        return False, f"无法连接运营后台：{type(e).__name__}"
    if code != 200 or not body.get("token"):
        return False, f"接入失败（{code}）：{body.get('error', '未知错误')}"
    _set_token(cfg["client_id"], body["token"])
    db.set_setting("ops_user_id", body.get("user_id", ""))
    return True, ""


def sync_now(force: bool = False) -> dict:
    """force=True 用于撤销授权：即使没有待发内容，也把“未授权”的状态同步给后台，由后台删除对应数据。"""
    with _sync_lock:
        process_pending_ai_messages()
        cfg = get_config()
        if not cfg["server_url"]:
            return {"ok": False, "error": "尚未配置运营后台地址，数据只保存在本机"}
        if not force and not (consents().get("profile") or consents().get("ai_chat")):
            return {"ok": False, "error": "尚未开启任何同步授权"}
        pending = db.q1("SELECT COUNT(*) AS n FROM sync_queue WHERE status='pending'")["n"]
        token = _get_token(cfg["client_id"])
        if not token:
            ok, err = _enroll()
            if not ok:
                db.set_setting("sync_last_error", err)
                _log("out", "接入失败", {}, False, err)
                return {"ok": False, "error": err}
            token = _get_token(cfg["client_id"])
        payload = build_payload()
        try:
            code, body = _post("/api/v1/sync", payload, token)
        except Exception as e:  # noqa: BLE001
            err = f"同步失败：{type(e).__name__}"
            db.set_setting("sync_last_error", err)
            _log("out", "同步请求失败", _fields(payload), False, err)
            return {"ok": False, "error": err}
        if code == 401:
            _set_token(cfg["client_id"], None)
            ok, err = _enroll()
            if ok:
                token = _get_token(cfg["client_id"])
                try:
                    code, body = _post("/api/v1/sync", payload, token)
                except Exception as e:  # noqa: BLE001
                    code, body = 0, {"error": str(e)}
        if code != 200:
            err = f"后台拒绝了同步（{code}）：{body.get('error', '')} {body.get('field', '')} {body.get('fields', '')}".strip()
            db.set_setting("sync_last_error", err[:300])
            _log("out", "同步被拒绝", _fields(payload), False, err[:300])
            return {"ok": False, "error": err}
        db.execute("UPDATE sync_queue SET status='sent', sent_at=?, error='' WHERE status='pending'", (db.now_iso(),))
        db.execute("UPDATE ai_messages SET share_status='sent', synced_at=? WHERE share_status='queued'", (db.now_iso(),))
        db.set_setting("sync_last_success", db.now_iso())
        db.set_setting("sync_last_error", "")
        acc = body.get("accepted", {})
        _log("out", "同步成功", _fields(payload), True, f"档案 {int(bool(acc.get('profile')))}，申请 {acc.get('applications', 0)} 条，问答 {acc.get('ai_messages', 0)} 条")
        return {"ok": True, "sent": pending, "accepted": acc}


def _fields(payload: dict) -> dict:
    return {
        "profile_fields": sorted((payload.get("profile") or {}).keys()),
        "applications": len(payload.get("applications") or []),
        "ai_messages": len(payload.get("ai_messages") or []),
    }


def _log(direction: str, summary: str, fields: dict, ok: bool, detail: str = "") -> None:
    db.execute("INSERT INTO sync_log(ts, direction, summary, fields, ok, detail) VALUES(?,?,?,?,?,?)", (db.now_iso(), direction, summary, db.jdumps(fields), int(ok), detail))


def clear_pending() -> dict:
    n = db.execute("DELETE FROM sync_queue WHERE status='pending'") or 0
    db.execute("UPDATE ai_messages SET share_status='blocked', share_note='用户已清除待发记录' WHERE share_status='queued'")
    _log("local", "清除待发记录", {}, True, f"清除 {n} 条")
    return {"ok": True, "cleared": n}


def request_delete() -> dict:
    cfg = get_config()
    if not cfg["server_url"]:
        return {"ok": False, "error": "尚未配置运营后台地址"}
    token = _get_token(cfg["client_id"])
    if not token:
        ok, err = _enroll()
        if not ok:
            return {"ok": False, "error": err}
        token = _get_token(cfg["client_id"])
    try:
        code, body = _post("/api/v1/delete-request", {}, token)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"无法连接运营后台：{type(e).__name__}"}
    if code != 200:
        return {"ok": False, "error": f"申请失败（{code}）：{body.get('error', '')}"}
    db.set_setting("sync_delete_requested", db.now_iso())
    db.execute("DELETE FROM sync_queue")
    db.execute("UPDATE ai_messages SET share_status='blocked', share_note='已申请删除已同步数据' WHERE share_status IN ('queued','sent','pending')")
    _log("out", "已申请删除已同步数据", {}, True, "")
    return {"ok": True, "status": body.get("status", "delete_requested")}


def _unused() -> Any:
    return hashlib, json

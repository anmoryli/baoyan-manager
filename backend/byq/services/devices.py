"""设备授权：每次启动重新验签，只有本进程收到的新鲜授权可以放行。"""
import base64
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .. import config, db
from . import device_identity, sync

LOG = logging.getLogger(__name__)
_until = 0.0
_account = None
MESSAGES = {
    "bound": "本机已绑定。",
    "unbound": "登录成功，请绑定本机。",
    "limit": "已绑定两台设备，请先解绑一台旧设备。",
    "conflict": "这台电脑已绑定其他账号，请用原账号解绑。",
    "revoked": "设备已解绑或登录失效，请重新登录。",
    "login": "请先登录并绑定本机。",
}


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _server_key():
    # 正式发行时内置公钥。首批联调由管理员把可信公钥放到系统公共目录。
    path = Path(__file__).resolve().parents[1] / "data" / "device-server.pem"
    if not path.is_file():
        path = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "BaoyanManager/device-server.pem"
    if not path.is_file():
        raise ValueError("尚未安装设备验证公钥，请联系管理员。")
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 3072:
        raise ValueError("设备验证公钥格式有误，请联系管理员。")
    return key


def _public(key):
    return _b64(key.public_key().public_bytes_raw())


def login_headers():
    # 登录前先确认已安装可信公钥。
    _server_key()
    return {"X-Device-Key": _public(device_identity.device_key())}


def _request(action, target, cfg, token):
    server_key = _server_key()
    key = device_identity.device_key()
    mac = device_identity.permanent_mac()
    box = server_key.encrypt(mac.encode("ascii"), padding.OAEP(
        mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    nonce = secrets.token_hex(16)
    payload = dict(action=action, nonce=nonce, issued_at=int(time.time()), client_id=cfg["client_id"],
                   user_id=cfg["user_id"], public_key=_public(key), mac_box=_b64(box),
                   target_id=target, token_hash=hashlib.sha256(token.encode()).hexdigest())
    raw = json.dumps(payload, separators=(",", ":")).encode()
    headers = {"Authorization": "Bearer " + token, "Idempotency-Key": nonce}
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(sync.PUBLIC_SERVER + "/api/v2/devices/" + action, headers=headers,
                                json=dict(payload=_b64(raw), signature=_b64(key.sign(raw))),
                                timeout=(4, 8), allow_redirects=False)
    if response.status_code in (401, 403):
        # 公网使用 HTTP，未签名的拒绝只能锁定，不能据此清除本机凭据。
        return {"state": "revoked", "devices": []}
    if response.status_code != 200:
        raise ValueError(f"设备服务暂不可用（HTTP {response.status_code}），请稍后重试。")
    obj = response.json()
    data = base64.b64decode(obj["payload"], validate=True)
    server_key.verify(base64.b64decode(obj["signature"], validate=True), data,
                      padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
    result = json.loads(data)
    if (result["nonce"] != nonce or result["user_id"] != cfg["user_id"]
            or result["client_id"] != cfg["client_id"] or result["action"] != action
            or result["state"] not in ("bound", "unbound", "limit", "conflict", "revoked")):
        raise ValueError("设备验证响应与本次请求不符。")
    rows = result["devices"]
    if not isinstance(rows, list) or len(rows) > 2:
        raise ValueError("服务器返回的设备数量异常。")
    # 本机界面只接收掩码。账号信息和完整地址不进入页面或日志。
    result["devices"] = [dict(device_id=d["device_id"], mac_mask=d["mac_mask"],
                              bound_at=d["bound_at"], last_seen_at=d["last_seen_at"], current=d["current"])
                         for d in rows]
    if any(not re.fullmatch(r"\*\*:\*\*:\*\*:\*\*:[0-9A-F]{2}:[0-9A-F]{2}", d["mac_mask"])
           or not isinstance(d["current"], bool) for d in rows):
        raise ValueError("设备列表格式异常。")
    if sum(d["current"] for d in rows) != int(result["state"] == "bound"):
        raise ValueError("本机绑定状态不一致。")
    result["verified"] = True
    return result


def allowed():
    # 用单调时钟控制复查窗口，重启后默认锁定，恢复备份也不能沿用其他账号的授权。
    return time.monotonic() < _until and _account == (
        db.get_setting("ops_user_id"), db.get_setting("ops_client_id"), db.get_setting("ops_server_url"))


def lock():
    global _until, _account
    _until = 0.0
    _account = None
    from . import agent
    run = agent.current_run()
    if run:
        run.cancel.set()


def _logout(cfg):
    sync._set_token(cfg["client_id"], None)
    for name in ("ops_user_id", "ops_email", "ops_enroll_key"):
        db.set_setting(name, "")
    # 换账号之前撤销本机上传许可，旧账号的待发内容不会随新账号上传。
    for kind in ("profile", "ai_chat"):
        sync.set_consent(kind, False)


def update(action="status", target=""):
    global _until, _account
    if action == "unbind" and (not isinstance(target, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", target)):
        raise ValueError("请选择要解绑的设备")
    with sync._sync_lock:
        cfg = sync.get_config()
        token = sync._get_token(cfg["client_id"]) if cfg["server_url"] == sync.PUBLIC_SERVER else None
        state, rows, message = "login", [], ""
        started = time.monotonic()
        try:
            if token:
                result = _request(action, target, cfg, token)
                state, rows = result["state"], result["devices"]
                if state == "revoked" and result.get("verified"):
                    _logout(cfg)
                    cfg = sync.get_config()
            if state == "bound":
                _account = (cfg["user_id"], cfg["client_id"], cfg["server_url"])
                _until = started + 75
            else:
                lock()
        except Exception as exc:
            lock()
            LOG.warning("设备验证失败 %s %s", action, type(exc).__name__)
            state = "offline"
            message = "设备验证失败，请检查网络、服务器和系统时间。"
            if type(exc) is ValueError and str(exc).startswith(("设备服务", "尚未安装", "未找到实体", "读取网卡失败")):
                message = str(exc)
            if isinstance(exc, InvalidSignature):
                message = "服务器签名验证失败，请联系管理员。"
        return dict(allowed=allowed(), state=state, message=message or MESSAGES[state],
                    config={k: cfg[k] for k in ("user_id", "email", "enrolled")}, devices=rows)

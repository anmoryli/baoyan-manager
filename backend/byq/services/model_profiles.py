"""模型清单按账号保存在本机。密钥单独存进系统凭据库。"""
import hashlib
import logging
import threading
import uuid
from urllib.parse import urlsplit

import requests

from .. import config, db
from . import llm

_lock = threading.RLock()
_default = {"id": "default", "name": "默认服务", "model": "跟随系统"}
_loopback = {"localhost", "127.0.0.1", "::1"}


def _store(owner):
    if not owner:
        raise PermissionError("请先登录再配置模型")
    return "model_profiles:" + str(owner)


def _state(owner):
    return db.get_setting(_store(owner), {"selected": "default", "items": []})


def catalog(owner):
    state = _state(owner)
    return {"selected": state["selected"], "items": [_default, *state["items"]]}


def _find(state, profile_id):
    for item in state["items"]:
        if item["id"] == profile_id:
            return item
    raise LookupError("模型已移除，请重新选择")


def _endpoint(value):
    # 限定明文请求只能发到本机。密钥只能通过请求头传递。
    if not isinstance(value, str) or not value or len(value) > 1024 or any(
            c.isspace() or c in "\\?#" or not c.isprintable() for c in value):
        raise ValueError("请填写完整的模型接口地址，去掉空格、查询参数和片段")
    url = urlsplit(value)
    if not url.hostname or url.username is not None or url.port == 0 or "%" in url.netloc:
        raise ValueError("请核对模型地址，地址里不要填写账号或密钥")
    local = url.hostname in _loopback
    if url.scheme != "https" and not (local and url.scheme == "http"):
        raise ValueError("云端接口需要 HTTPS，HTTP 仅限本机回环地址")
    if url.path.rstrip("/").endswith("/chat/completions"):
        raise ValueError("请填写基础地址，去掉末尾的 /chat/completions")
    return local


def _credential(action, owner, item, secret=""):
    # 地址改变后凭据名也会改变，备份中的模型改指其他主机时取不到原密钥。
    identity = "\n".join((str(owner), item["id"], item["base_url"]))
    user = "model-" + hashlib.sha256(identity.encode()).hexdigest()
    try:
        import keyring
        if action == "get":
            return keyring.get_password(config.KEYRING_SERVICE, user)
        if action == "set":
            keyring.set_password(config.KEYRING_SERVICE, user, secret)
        elif keyring.get_password(config.KEYRING_SERVICE, user) is not None:
            keyring.delete_password(config.KEYRING_SERVICE, user)
    except Exception as exc:
        logging.warning("模型凭据操作失败 %s %s", action, type(exc).__name__)
        raise RuntimeError("系统凭据库不可用，请解锁后重试") from None


def _text(data, key, limit):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (value and not value.isprintable()):
        raise ValueError("请检查名称、密钥或地址的长度及换行符")
    return value.strip()


def save(owner, data):
    name, model = _text(data, "name", 80), _text(data, "model", 256)
    address = _text(data, "base_url", 1024).rstrip("/")
    key = _text(data, "api_key", 4096)
    mode = data.get("mode", "json_local")
    if not name or not model or mode not in ("native", "json_local"):
        raise ValueError("请填写配置名、模型编号并选择调用方式")
    local = _endpoint(address)
    if key and (not key.isascii() or " " in key):
        raise ValueError("请核对 API 密钥中是否包含空格或中文")
    with _lock:
        state = _state(owner)
        old = _find(state, data["id"]) if data.get("id") else None
        if old and old["base_url"] != address:
            raise ValueError("切换服务地址请新建配置，原密钥只用于原地址")
        has_key = bool(key or (old and old["has_key"] and not data.get("clear_key")))
        if not local and not has_key:
            raise ValueError("云端模型需要 API 密钥")
        item = dict(id=old["id"] if old else uuid.uuid4().hex, name=name, model=model,
                    base_url=address, mode=mode, has_key=has_key)
        if old:
            state["items"][state["items"].index(old)] = item
        else:
            state["items"].append(item)
        previous = _credential("get", owner, old) if old and old["has_key"] else None
        if key:
            _credential("set", owner, item, key)
        elif previous and not has_key:
            _credential("delete", owner, item)
        try:
            db.set_setting(_store(owner), state)
        except Exception:
            # 数据库写入中断时，凭据也恢复到修改前的状态。
            if key or previous:
                _credential("set" if previous else "delete", owner, item, previous)
            raise
        return item


def select(owner, profile_id):
    with _lock:
        state = _state(owner)
        if profile_id != "default":
            _find(state, profile_id)
        state["selected"] = profile_id
        db.set_setting(_store(owner), state)


def remove(owner, profile_id):
    with _lock:
        state = _state(owner)
        item = _find(state, profile_id)
        state["items"].remove(item)
        if state["selected"] == profile_id:
            state["selected"] = "default"
        previous = _credential("get", owner, item) if item["has_key"] else None
        if previous:
            _credential("delete", owner, item)
        try:
            db.set_setting(_store(owner), state)
        except Exception:
            if previous:
                _credential("set", owner, item, previous)
            raise


def resolve(owner: str, profile_id: str = "") -> dict:
    with _lock:
        state = _state(owner)
        choice = profile_id or state["selected"]
        if choice != "default":
            item = _find(state, choice)
            local = _endpoint(item["base_url"])
            key = _credential("get", owner, item) if item["has_key"] else None
            if not key and (not local or item["has_key"]):
                raise ValueError("本机未找到该模型密钥，请编辑配置并重新填写")
            return dict(source="custom", base_url=item["base_url"], model=item["model"],
                        api_key=key or "local", anonymous=not key, timeout=120, mode=item["mode"])
    # 获取默认模型配置也会用到设备凭据。明文公网地址只读本机配置。
    server = urlsplit(db.get_setting("ops_server_url", "") or "")
    if server.scheme == "http" and server.hostname not in _loopback:
        cfg = dict(llm._local_config(), source="local")
        if not cfg.get("base_url"):
            raise ValueError("默认服务尚未启用 HTTPS。请在模型设置选择本机模型或 HTTPS 云端模型。")
    else:
        cfg = llm.load_config()
    url = urlsplit(cfg.get("base_url", ""))
    if url.scheme == "http" and url.hostname not in _loopback:
        local = llm._local_config()
        dest = urlsplit(local["base_url"])
        if local["model"] and ((dest.scheme == "https" and local["api_key"])
                               or dest.hostname in _loopback):
            cfg = dict(local, source="local")
            url = dest
    if url.hostname in _loopback and not cfg["api_key"]:
        cfg = dict(cfg, api_key="local", anonymous=True)
    if not llm.is_configured(cfg):
        raise llm.NotConfigured(cfg.get("reason", llm.UNAVAILABLE))
    return cfg


def probe(owner, profile_id):
    cfg = resolve(owner, profile_id)
    _endpoint(cfg["base_url"])
    headers = {}
    if not cfg.get("anonymous"):
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    if "revision" in cfg:
        headers["X-Config-Revision"] = str(cfg["revision"])
    payload = {"model": cfg["model"], "messages": [{"role": "user", "content": "Reply OK"}],
               "max_tokens": min(32, cfg.get("max_output_tokens", 32)), "stream": False}
    # 只发送固定短句。错误响应可能含密钥或内部信息，界面只展示状态码。
    try:
        with requests.Session() as session:
            session.trust_env = False
            result = session.post(cfg["base_url"].rstrip("/") + "/chat/completions",
                                  json=payload, headers=headers, allow_redirects=False,
                                  timeout=(5, 30), verify=cfg.get("ca") or True)
            if result.status_code != 200:
                raise RuntimeError(f"连接测试返回 HTTP {result.status_code}，请核对地址、模型和密钥")
            message = result.json()["choices"][0]["message"]
            if not isinstance(message, dict) or not message.get("content"):
                raise RuntimeError("模型未返回文本，请检查接口的聊天协议")
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        logging.warning("模型连接测试失败 %s", type(exc).__name__)
        raise RuntimeError("连接测试失败，请检查服务状态、证书和接口格式") from None
    return cfg["model"]

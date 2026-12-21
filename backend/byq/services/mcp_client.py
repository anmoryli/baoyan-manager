"""本机 MCP 客户端。发现、授权、执行分开，模型只能看见已勾选的工具。"""
from __future__ import annotations

import hashlib
import json
import math
import queue
import re
import threading
import time
import uuid
from urllib.parse import urlsplit

import requests

from .. import config, db

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
LIMIT = 2 * 1024 * 1024
_lock = threading.RLock()


def _address(url):
    url = str(url or "").strip()
    p = urlsplit(url)
    local = p.hostname in ("localhost", "127.0.0.1", "::1")
    if (not p.hostname or not (p.scheme == "https" or local and p.scheme == "http")
            or p.username is not None or p.password is not None or p.query or p.fragment
            or "\\" in url or any(c.isspace() for c in url)):
        raise ValueError("请填写 HTTPS 地址或本机 HTTP 地址，凭据请单独填写")
    return url


def _read(response, rid, cancel, end):
    # SSE 服务在返回结果后可以保持连接。收到对应请求的结果就关流。
    kind = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if kind not in ("text/event-stream", "application/json"):
        raise ValueError("MCP 响应格式不受支持")
    buf = bytearray()
    size = 0

    def decode():
        result = json.loads(buf.decode("utf-8"))
        if not isinstance(result, dict) or result.get("jsonrpc") != "2.0":
            raise ValueError("MCP 消息格式错误")
        if result.get("id") != rid:
            return None
        if "error" in result:
            raise ValueError("MCP 服务拒绝请求，请核对权限与参数")
        if not isinstance(result.get("result"), dict):
            raise ValueError("MCP 结果格式错误")
        return result["result"]

    for chunk in response.iter_content(chunk_size=4096):
        if cancel.is_set() or time.monotonic() >= end:
            raise RuntimeError("MCP 操作已取消或超时")
        size += len(chunk)
        if size > LIMIT:
            raise ValueError("MCP 响应超过 2 MB，请缩小查询范围")
        buf.extend(chunk)
        if kind == "text/event-stream":
            while True:
                separator = re.search(rb"\r?\n\r?\n", buf)
                if not separator:
                    break
                event = buf[:separator.start()]
                del buf[:separator.end()]
                body = b"\n".join(x[5:].lstrip() for x in event.splitlines() if x.startswith(b"data:"))
                if not body:
                    continue
                tail, buf = buf, bytearray(body)
                result = decode()
                buf = tail
                if result is not None:
                    return result
    if kind == "application/json":
        result = decode()
        if result is not None:
            return result
    raise ValueError("MCP 服务没有返回匹配的请求结果")


def _exchange(url, token, cancel, action, timeout=30):
    """网络等待放在独立线程。主线程可即时响应取消，并通知对端停止当前工具。"""
    out = queue.Queue()
    stop = threading.Event()
    end = time.monotonic() + timeout
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + token
    active = {}

    def rpc(method, params):
        remaining = end - time.monotonic()
        if stop.is_set() or cancel.is_set() or remaining <= 0:
            raise RuntimeError("MCP 请求已停止")
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        rid = None
        if not method.startswith("notifications/"):
            rid = msg["id"] = uuid.uuid4().hex
        active.update(method=method, rid=rid)
        with session.post(url, headers=headers, json=msg, stream=True,
                          timeout=(min(5, remaining), remaining), allow_redirects=False) as r:
            if r.status_code not in (200, 202, 204):
                raise ValueError(f"MCP 请求失败（HTTP {r.status_code}）")
            if method == "initialize" and "Mcp-Session-Id" in r.headers:
                headers["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
            if rid is not None:
                return _read(r, rid, stop, end)

    def worker():
        try:
            with session:
                init = rpc("initialize", {"protocolVersion": VERSIONS[0], "capabilities": {},
                                         "clientInfo": {"name": "baoyan-manager", "version": __version__}})
                version = init.get("protocolVersion")
                if version not in VERSIONS or "tools" not in init.get("capabilities", {}):
                    raise ValueError("MCP 协议版本不兼容，或服务未提供工具")
                headers["MCP-Protocol-Version"] = version
                rpc("notifications/initialized", {})
                out.put(action(rpc))
        except requests.Timeout:
            out.put(RuntimeError("MCP 服务超时，请检查连接"))
        except requests.RequestException:
            out.put(ValueError("连接 MCP 服务失败，请核对地址和证书"))
        except Exception as exc:
            out.put(exc)

    def notify(request_id):
        try:
            with requests.Session() as sender:
                sender.trust_env = False
                with sender.post(url, headers=headers.copy(), json={"jsonrpc":"2.0",
                                 "method":"notifications/cancelled","params":{"requestId":request_id}},
                                 timeout=2, stream=True, allow_redirects=False):
                    pass
        except requests.RequestException:
            import logging
            logging.getLogger(__name__).warning("MCP 服务未接收取消通知")

    from .. import __version__
    if cancel.is_set():
        raise RuntimeError("MCP 操作已取消")
    session = requests.Session()
    session.trust_env = False  # 不读取系统代理或 netrc 里的其他账户凭据。
    threading.Thread(target=worker, daemon=True).start()
    while not cancel.is_set() and time.monotonic() < end:
        try:
            result = out.get(timeout=0.05)
        except queue.Empty:
            continue
        if isinstance(result, Exception):
            raise result
        if not cancel.is_set():
            return result
    stop.set()
    if active.get("rid") and active["method"] != "initialize":
        threading.Thread(target=notify, args=(active["rid"],), daemon=True).start()
    raise RuntimeError("MCP 操作已取消" if cancel.is_set() else "MCP 操作超时")


def _check(value, schema, path="参数", depth=0):
    """只接受工具声明过的参数。暂不支持的校验关键字直接提示，防止误放行。"""
    if depth > 20 or not isinstance(schema, dict):
        raise ValueError(f"{path} 结构过深或类型错误")
    allowed = {"type","title","description","default","examples","$schema","$id","$comment",
               "required","properties","additionalProperties","items","minItems","maxItems",
               "minLength","maxLength","minimum","maximum","enum","const","anyOf","oneOf"}
    if set(schema) - allowed:
        raise ValueError(f"{path} 包含暂不支持的约束，请简化工具参数结构")
    for op in ("anyOf", "oneOf"):
        if op in schema:
            matched = 0
            for branch in schema[op]:
                try:
                    _check(value, branch, path, depth+1)
                    matched += 1
                except ValueError:
                    continue
            if not matched or op == "oneOf" and matched != 1:
                raise ValueError(f"{path} 与可选类型不匹配")
    kind = schema.get("type")
    actual = {dict:"object",list:"array",str:"string",int:"integer",float:"number",bool:"boolean",type(None):"null"}.get(type(value))
    choices = kind if isinstance(kind,list) else [kind]
    if kind and actual not in choices and not (actual=="integer" and "number" in choices):
        raise ValueError(f"{path} 应为 {kind}")
    if "enum" in schema or "const" in schema:
        if not any(value==v and type(v) is type(value) for v in schema.get("enum",[schema.get("const")])):
            raise ValueError(f"{path} 超出选项范围")
    if isinstance(value,dict):
        props = schema.get("properties",{})
        for k in schema.get("required",[]):
            if k not in value:
                raise ValueError(f"{path} 缺少 {k}")
        for k, v in value.items():
            child = props.get(k,schema.get("additionalProperties",False))
            if child is False:
                raise ValueError(f"{path} 未声明字段 {k}")
            if child is not True:
                _check(v,child,f"{path}.{k}",depth+1)
    if isinstance(value,list):
        if not schema.get("minItems",0)<=len(value)<=schema.get("maxItems",math.inf):
            raise ValueError(f"{path} 数量超限")
        for i,v in enumerate(value):
            _check(v,schema.get("items",{}),f"{path}[{i}]",depth+1)
    if isinstance(value,str) and not schema.get("minLength",0)<=len(value)<=schema.get("maxLength",math.inf):
        raise ValueError(f"{path} 长度超限")
    if actual in ("integer","number") and not schema.get("minimum",-math.inf)<=value<=schema.get("maximum",math.inf):
        raise ValueError(f"{path} 超出取值范围")

def servers(owner):
    if not owner:
        raise PermissionError("请先登录")
    return db.get_setting("mcp.servers."+str(owner), [])


def _store(owner, entries):
    db.set_setting("mcp.servers."+str(owner), entries)


def _discover(rpc):
    output = []
    cursor = None
    for _ in range(20):
        result = rpc("tools/list", {"cursor":cursor} if cursor else {})
        if not isinstance(result.get("tools"),list):
            raise ValueError("MCP 工具清单格式错误")
        for item in result["tools"]:
            schema = item.get("inputSchema")
            name = item.get("name")
            if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
                raise ValueError("MCP 工具名格式错误")
            if not isinstance(schema,dict) or schema.get("type")!="object":
                raise ValueError("工具的输入必须是对象")
            if any(t["name"]==name for t in output):
                raise ValueError("MCP 服务返回重复工具名")
            output.append(dict(name=name, description=str(item.get("description",""))[:1200], schema=schema))
            if len(output)>256:
                raise ValueError("服务超过 256 个工具，请先在服务端缩小范围")
        cursor=result.get("nextCursor")
        if not cursor:
            return output
    raise ValueError("MCP 工具分页过多")


def _secret(owner, sid):
    return f"mcp:{owner}:{sid}"


def _token(owner, s):
    if not s["authenticated"]:
        return ""
    import keyring
    token=keyring.get_password(config.KEYRING_SERVICE,_secret(owner,s["id"]))
    if not token:
        raise PermissionError("请重新填写 MCP 令牌并发现工具")
    return token


def discover(owner, data):
    url=_address(data.get("url"))
    name=str(data.get("name") or "").strip()
    if not name or len(name)>64:
        raise ValueError("请填写服务名称，最多 64 字")
    sid=hashlib.sha256(url.encode()).hexdigest()[:20]
    previous=next((s for s in servers(owner) if s["id"]==sid),None)
    token=str(data.get("token") or "").strip()
    if not token and previous and data.get("reuse") is True:
        token=_token(owner,previous)
    if token and (not token.isascii() or not token.isprintable()):
        raise ValueError("访问令牌格式错误")
    found=_exchange(url,token,threading.Event(),_discover,timeout=20)
    # 重新发现后重新勾选授权。标识包含签名，拒绝用旧的弹窗授权调用变更后的工具。
    generation=uuid.uuid4().hex
    for tool in found:
        digest=hashlib.sha256((generation+json.dumps(tool,sort_keys=True)).encode()).hexdigest()[:16]
        tool["key"]="mcp_"+digest+"_"+re.sub(r"[^A-Za-z0-9_-]","_",tool["name"])[:40]
    entry=dict(id=sid,name=name,url=url,authenticated=bool(token),tools=found,allowed=[],revision=generation)
    with _lock:
        current=servers(owner)
        if next((s for s in current if s["id"]==sid),None)!=previous:
            raise RuntimeError("配置已变动，请刷新后重试")
        if token or previous and previous["authenticated"]:
            import keyring
            if token:
                keyring.set_password(config.KEYRING_SERVICE,_secret(owner,sid),token)
            else:
                keyring.delete_password(config.KEYRING_SERVICE,_secret(owner,sid))
        _store(owner,[entry]+[s for s in current if s["id"]!=sid])
    return entry


def authorize(owner, data):
    with _lock:
        entries=servers(owner)
        entry=next((s for s in entries if s["id"]==data.get("id")),None)
        if not entry or entry["revision"]!=data.get("revision"):
            raise RuntimeError("配置已变动，请刷新")
        selected=data.get("allowed")
        if not isinstance(selected,list) or any(k not in [t["key"] for t in entry["tools"]] for k in selected):
            raise ValueError("请选择当前服务已发现的工具")
        entry["allowed"]=selected
        entry["revision"]=uuid.uuid4().hex
        _store(owner,entries)
        return entry


def _enabled(owner):
    for s in servers(owner):
        for t in s["tools"]:
            if t["key"] in s["allowed"]:
                yield s,t


def tools(owner:str)->list[dict]:
    return [{"type":"function","function":{"name":t["key"],"description":s["name"]+" / "+t["name"]+" "+t["description"],
                                            "parameters":t["schema"]}} for s,t in _enabled(owner)]


def _resolve(owner,name,arguments):
    for s,t in _enabled(owner):
        if t["key"]==name:
            if not isinstance(arguments,dict) or len(json.dumps(arguments,allow_nan=False))>65536:
                raise ValueError("请提交 64 KB 以内的参数对象")
            _check(arguments,t["schema"])
            return s,t
    raise PermissionError("未授权此 MCP 工具，请先在设置中勾选")


def preview(owner,name,arguments):
    s,t=_resolve(owner,name,arguments)
    return dict(server=s["name"],url=s["url"],tool=t["name"],arguments=arguments)


def call(owner:str,name:str,arguments:dict,cancel:threading.Event)->str:
    s,t=_resolve(owner,name,arguments)
    def invoke(rpc):
        _resolve(owner,name,arguments)
        return rpc("tools/call",{"name":t["name"],"arguments":arguments})
    result=_exchange(_address(s["url"]),_token(owner,s),cancel,invoke)
    if result.get("isError"):
        raise RuntimeError("MCP 工具执行失败，请检查输入与服务权限")
    # 仅把文本和结构化结果交回模型，避免二进制附件随对话上传。
    content=[item["text"] for item in result.get("content",[]) if item.get("type")=="text"]
    return json.dumps({"source":s["name"],"text":content,"data":result.get("structuredContent")},
                      ensure_ascii=False)[:24000]

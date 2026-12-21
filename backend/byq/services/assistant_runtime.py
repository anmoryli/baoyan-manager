"""多智能体运行层。持久内容进数据库，线程里只放正在执行的请求和停止信号。"""
import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import date

from .. import db
from . import assistant_stream, assistant_tools, mcp_client, memory, model_profiles

_live = {}
_lock = threading.RLock()


def init_db():
    with db.tx() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS assistant_turns(
          id TEXT PRIMARY KEY, owner TEXT NOT NULL, thread TEXT NOT NULL, role TEXT NOT NULL,
          question TEXT NOT NULL, model TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL, trace TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_assistant_owner ON assistant_turns(owner,thread)")
        conn.execute("UPDATE assistant_turns SET status='cancelled' WHERE status='running'")


def history(user, thread=None):
    fields = "id,thread,role,question,model,status,created_at"
    if thread:
        return db.q(f"SELECT {fields},answer,error,trace FROM assistant_turns WHERE owner=? AND thread=? ORDER BY rowid",
                    (user, thread))
    return db.q(f"""SELECT {fields} FROM assistant_turns WHERE rowid IN
                 (SELECT MAX(rowid) FROM assistant_turns WHERE owner=? GROUP BY thread)
                 ORDER BY rowid DESC LIMIT 100""", (user,))


def _model(user, profile):
    cfg = model_profiles.resolve(user, profile)
    model_profiles._endpoint(cfg["base_url"])
    return cfg


def prepare(user, data, *, direct=False):
    role = data.get("role")
    question = data.get("question")
    if not isinstance(question, str):
        raise ValueError("请输入问题")
    question = question.strip()
    if not isinstance(role, str) or role not in assistant_tools.ROLES or not question or len(question) > 24000:
        raise ValueError("请选择智能体并填写 1 到 24000 字的问题")
    cfg = _model(user, data.get("profile", ""))
    context = []
    thread = data.get("thread")
    if thread and not isinstance(thread, str):
        raise ValueError("请核对会话编号")
    if thread:
        turns = history(user, thread)
        if not turns or turns[-1]["role"] != role:
            raise ValueError("切换智能体后请新开对话")
        # 最近几轮仅留在同一会话内。跨会话只读取本人允许引用的长期记忆。
        for turn in turns[-6:]:
            if turn["status"] == "done":
                context.append("上轮提问：" + turn["question"][:600] + "\n上轮回答：" + turn["answer"][:1200])
    sources = []
    external = role not in ("心理支持", "成长助手")
    if direct and external and data.get("select"):
        if not isinstance(data["select"], str):
            raise ValueError("请核对所选记录")
        record = assistant_tools.selected(user, data["select"])
        if record:
            sources.append("当前记录")
            context.append("当前记录：" + db.jdumps(record)[:5000])
    if data.get("context") and external:
        if not isinstance(data["context"], dict):
            raise ValueError("请核对页面资料")
        record = assistant_tools.page_context(data["context"])
        if record:
            sources.append("当前页面")
            context.append("当前页面：" + db.jdumps(record)[:5000])
    if role != "心理支持" and (direct or data.get("memory") is True):
        for r in memory.recall(user, question):
            sources.append("记忆 · " + r["title"])
            context.append(f"记忆 {r['id']} · {r['title']}：{r['content']}")
    tools = assistant_tools.ROLES[role][1] if direct else data.get("tools", [])
    if not isinstance(tools, list) or len(tools) > 4:
        raise ValueError("请核对工具列表")
    for name in tools:
        result = assistant_tools.read(user, role, name, str(data.get("keyword", ""))[:100])
        sources.append(name)
        context.append(name + "：" + db.jdumps(result)[:6500])
    use_mcp = external and (cfg.get("mode") != "json_local" if direct else data.get("mcp") is True)
    if use_mcp and cfg.get("mode") == "json_local":
        raise ValueError("当前模型只接收普通消息，请切换到支持工具调用的模型")
    available = mcp_client.tools(user) if use_mcp else []
    if use_mcp and not available and not direct:
        raise ValueError("请先在 MCP 工具设置中授权需要使用的工具")
    # 长问题优先保留原文，按来源均分余下空间。
    if direct and context:
        limit = (32000 - len(question)) // len(context) - 2
        context = [part[:limit] for part in context]
    text = "\n\n".join([*context, question])
    return dict(question=question, role=role, thread=thread, profile=data.get("profile", ""), model=cfg["model"],
                destination=cfg["base_url"], text=text, sources=sources,
                tool_names=[t["function"]["name"] for t in available])


class Turn:
    def __init__(self, user, data, cfg, tools):
        self.user = user
        self.id = uuid.uuid4().hex
        self.thread = data.get("thread") or self.id
        self.role = data["role"]
        self.text = data["text"]
        self.cfg = cfg
        self.tools = tools
        self.cancel = threading.Event()
        self.pending = self.decision = None
        self.task = self.loop = None
        self.answer = ""
        self.flushed = 0
        self.trace = list(data.get("sources", []))

    def flush(self):
        db.execute("UPDATE assistant_turns SET answer=?,trace=? WHERE id=? AND status='running'",
                   (self.answer, db.jdumps(self.trace), self.id))
        self.flushed = time.monotonic()

    def token(self, value):
        if self.cancel.is_set():
            raise asyncio.CancelledError
        self.answer += value
        if time.monotonic() - self.flushed > 0.12:
            self.flush()

    async def invoke(self, call):
        fn = call["function"]
        name = fn["name"]
        if name not in {t["function"]["name"] for t in self.tools}:
            raise ValueError("模型请求了本轮未授权的工具")
        args = json.loads(fn["arguments"] or "{}")
        preview = mcp_client.preview(self.user, name, args)
        # 每次请求独立确认，过期的按钮无法批准下一次操作。
        with _lock:
            self.decision = None
            self.pending = dict(preview, ticket=uuid.uuid4().hex)
        deadline = time.monotonic() + 120
        while self.decision is None and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        with _lock:
            self.pending = None
        if not self.decision:
            self.trace.append(preview["tool"] + " · 已拒绝或超时")
            self.flush()
            return "学生拒绝了这次调用，请直接依据已有资料作答。"
        if preview != mcp_client.preview(self.user, name, args):
            raise ValueError("外部工具配置已变化，请重新发起对话")
        self.trace.append(preview["tool"] + " · 正在调用")
        self.flush()
        result = await asyncio.to_thread(mcp_client.call, self.user, name, args, self.cancel)
        self.trace[-1] = preview["tool"] + " · 已完成 · " + result[:300]
        self.flush()
        return result[:8000]

    async def generate(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.cancel.is_set():
            raise asyncio.CancelledError
        prompt = assistant_tools.COMMON + str(date.today()) + "。" + assistant_tools.ROLES[self.role][0]
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": self.text}]
        # 限制外部调用次数，最后一轮收起工具，要求模型汇总结果。
        for i in range(5):
            prior = len(self.answer)
            calls = await assistant_stream.complete(self.cfg, messages, self.tools if i < 4 else [], self.token)
            if not calls:
                if not self.answer.strip():
                    raise RuntimeError("模型没有返回正文")
                return
            if i == 4:
                raise RuntimeError("已达到本轮工具调用上限")
            messages.append({"role": "assistant", "content": self.answer[prior:] or None, "tool_calls": calls})
            for call in calls:
                output = await self.invoke(call)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})

    def run(self):
        status, error = "done", ""
        try:
            asyncio.run(self.generate())
        except asyncio.CancelledError:
            status = "cancelled"
        except Exception as exc:
            logging.warning("智能体运行失败 %s %s", self.role, type(exc).__name__)
            status = "failed"
            error = str(exc)[:200] if type(exc) in (RuntimeError, ValueError, PermissionError) else "模型连接或响应异常，请检查服务与模型配置"
        finally:
            with _lock:
                if self.cancel.is_set():
                    status, error = "cancelled", ""
                if status != "done" and self.trace and self.trace[-1].endswith(" · 正在调用"):
                    self.trace[-1] = self.trace[-1].replace(" · 正在调用", " · 已停止" if status=="cancelled" else " · 中断")
                _live.pop(self.id, None)
                db.execute("UPDATE assistant_turns SET status=?,answer=?,error=?,trace=? WHERE id=?",
                           (status, self.answer, error, db.jdumps(self.trace), self.id))


def start(user, data):
    direct = data.get("direct") is True
    if direct:
        # 由后端重新组装模型输入，忽略请求里伪造的工具权限、正文和来源。
        data = prepare(user, data, direct=True)
    elif data.get("consent") is not True:
        raise PermissionError("请确认发送内容")
    if data.get("role") not in assistant_tools.ROLES or not isinstance(data.get("text"), str) or not 0 < len(data["text"].strip()) <= 32000:
        raise ValueError("请核对智能体和发送内容，最多 32000 字")
    if not isinstance(data.get("sources", []), list) or not all(isinstance(s,str) for s in data.get("sources", [])):
        raise ValueError("请重新预览资料来源")
    if not isinstance(data.get("question", ""), str):
        raise ValueError("请输入问题")
    if data.get("thread"):
        turns = history(user, data["thread"])
        if not turns or turns[-1]["role"] != data["role"]:
            raise PermissionError("会话与当前账号或智能体不匹配")
    cfg = _model(user, data.get("profile", ""))
    if (cfg["base_url"], cfg["model"]) != (data.get("destination"), data.get("model")):
        raise RuntimeError("模型配置已变化，请重新预览")
    names = data.get("tool_names") or []
    tools = []
    if names:
        if data["role"] in ("心理支持", "成长助手") or cfg.get("mode") == "json_local":
            raise PermissionError("当前场景不开放外部工具")
        tools = [t for t in mcp_client.tools(user) if t["function"]["name"] in names]
        if len(tools) != len(names):
            raise RuntimeError("工具权限有变化，请重新预览")
    turn = Turn(user, data, cfg, tools)
    with _lock:
        if any(t.user == user for t in _live.values()):
            raise RuntimeError("当前账号有回答正在生成，请先停止或等待结束")
        # 消息和它带来的长期记忆一起落库，只从学生输入中提取。
        with db.tx() as conn:
            conn.execute("""INSERT INTO assistant_turns(id,owner,thread,role,question,model,status,trace,created_at)
                      VALUES(?,?,?,?,?,?,'running',?,?)""",
                   (turn.id, user, turn.thread, turn.role, data.get("question") or turn.text, cfg["model"],
                    db.jdumps(turn.trace), db.now_iso()))
            if direct and turn.role != "心理支持":
                memory.learn(user, data["question"], turn.role, turn.id, connection=conn)
        _live[turn.id] = turn
        threading.Thread(target=turn.run, daemon=True, name="assistant-" + turn.id[:8]).start()
    return {"id": turn.id, "thread": turn.thread}


def detail(user, key):
    with _lock:
        row = db.q1("SELECT id,thread,status,answer,error,trace FROM assistant_turns WHERE id=? AND owner=?", (key, user))
        if not row:
            raise LookupError("未找到该对话")
        live = _live.get(key)
        row["pending"] = live.pending if live else None
        row["trace"] = json.loads(row["trace"])
        return row


def control(user, key, data):
    with _lock:
        turn = _live.get(key)
        if not turn or turn.user != user:
            raise LookupError("该对话已结束或不存在")
        if data.get("stop") is True:
            turn.cancel.set()
            if turn.loop and not turn.loop.is_closed() and turn.task and not turn.task.done():
                turn.loop.call_soon_threadsafe(turn.task.cancel)
        elif turn.pending and turn.decision is None and turn.pending["ticket"] == data.get("ticket"):
            turn.decision = data.get("approved") is True
        else:
            raise RuntimeError("工具确认已经失效")

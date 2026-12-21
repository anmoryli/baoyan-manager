"""统一分配对话、记忆和工具的上下文。完整对话留在原表，大结果按轮次归档。"""
from datetime import datetime
import json
import re
from uuid import uuid4

from .. import db
from . import memory

# 没有绑定特定模型的分词器。中文按字、连续英文和数字约两字符一份估算。
BUDGET = 16000
PROTECTED = re.compile(r"[^，。；\n]{0,26}(?:\d+(?:[./:%-]\d+)*|不得|不要|必须|截止|确认|拒绝|待办|改期|未完成|取消|已提交|待核对)[^，。；\n]{0,26}")


def recall(user, question):
    """只有明确问过去某个时点才查看旧版本，普通截止日期沿用当前事实。"""
    point = re.search(r"(?:截至|回到|当时在|回顾|查询当时|还原到)\s*(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})", question)
    if point:
        year, month, day = map(int, point.groups())
        when = datetime(year, month, day, 23, 59, 59, 999999).astimezone()
        return memory.recall(user, question, as_of=when.isoformat())
    return memory.recall(user, question)


def init_db():
    with db.tx() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS assistant_archive (
            id TEXT PRIMARY KEY,owner TEXT NOT NULL,turn_id TEXT NOT NULL,body TEXT NOT NULL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS archive_owner ON assistant_archive(owner,turn_id)")


def archive(owner, turn_id, entries):
    if entries:
        db.executemany("INSERT OR IGNORE INTO assistant_archive VALUES(?,?,?,?)",
                       [(key, owner, turn_id, value) for key, value in entries])


def tokens(text):
    return (len(text) * 2 - len(text.encode("ascii", "ignore")) + 1) // 2


def clip(text, limit):
    if limit <= 0:
        return ""
    if tokens(text) <= limit:
        return text
    lo, hi = 0, min(len(text), 2 * limit)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if tokens(text[:mid]) <= limit - 1:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def digest(text, limit):
    """关键日期、阈值、决定和未办事项先占位，剩下的空间展示开头。"""
    if tokens(text) <= limit:
        return text
    facts = list(dict.fromkeys(m.group().strip() for m in PROTECTED.finditer(text)))
    block = ""
    if facts:
        block = clip("\n【受保护事实】" + "；".join(reversed(facts)), limit // 2)
    return clip(text, limit - tokens(block)) + block


def history(turns, limit):
    rows = [t for t in turns if t["status"] == "done"]
    if not rows or limit < 50:
        return ""

    def pair(t):
        return "上轮提问：" + t["question"] + "".join("\n用户补充：" + part for part in t.get("steered", [])) + "\n上轮回答：" + t["answer"]

    # 历史额度用到 65% 时开始分层。冷层只留一个会话引用，原文可从最近对话查看。
    recent = "\n".join(pair(t) for t in rows[-6:])
    if len(rows) <= 6 and tokens(recent) < limit * .65:
        return recent
    hot = []
    left = int(limit * .6)
    for row in reversed(rows[-4:]):
        if left < 60:
            break
        text = digest(pair(row), left - 1)
        hot.insert(0, text)
        left -= tokens(text) + 1
    older = rows[:len(rows) - len(hot)]
    warm = []
    for t in older[-8:]:
        trace = t.get("trace") or []
        if isinstance(trace, str):
            trace = json.loads(trace)
        warm.append(digest(pair(t) + "\n调用与结果：" + "、".join(trace), max(40, limit // 32)))
    parts = []
    if len(older) > 8:
        cold = older[:-8]
        summary = "\n".join(t["question"][:120] + " " + t["answer"][-160:] for t in cold)
        parts.append("会话归档 " + rows[0]["thread"] + " · " + digest(summary, limit // 10))
    if warm:
        parts.append("此前决定与进展\n" + "\n".join(warm))
    recent = "\n".join(hot)
    return clip("\n".join(parts), limit - tokens(recent) - 1) + "\n" + recent


def tool_text(text, limit, entries):
    if tokens(text) <= limit:
        return text
    if text.startswith("完整结果归档 "):
        return clip(text, limit)
    key = uuid4().hex
    entries.append((key, text))
    ref = "完整结果归档 " + key + "\n"
    return clip(ref + digest(text, limit - tokens(ref)), limit)


def compose(question, turns, context, memories):
    # 当前问题始终完整保留。为系统指令预留 16%，其余对话、工具、记忆按 30/38/16 分配。
    usable = min(BUDGET, max(0, (32000 - len(question) - 100) // 2))
    entries, parts = [], []
    prior = history(turns, int(usable * .30))
    if prior:
        parts.append(prior)
    left = int(usable * .16)
    for r in sorted(memories, key=lambda m: not m.get("protected")):
        line = (f"记忆 {r['id']} · {r['title']}：{r['content']} "
                f"（{r.get('kind','fact')}，{r.get('status','active')}，重要性 {r.get('importance',0.5)}，"
                f"{r.get('validFrom','')} 至 {r.get('validTo') or '当前'}，来源 {r.get('thread') or ''}/{r.get('turnId') or '手动'}）")
        if tokens(line) <= left:
            parts.append(line)
            left -= tokens(line) + 2
    for result in context:
        parts.append(tool_text(result, int(usable * .38) // len(context), entries))
    return "\n\n".join([*parts, question]), entries


def fit(owner, turn_id, messages):
    """多次 MCP 调用共用工具额度，按请求编号保存原文，后续轮次复用归档引用。"""
    outputs = [m for m in messages if m["role"] == "tool"]
    if not outputs:
        return
    entries = []
    used = sum(tokens(m.get("content") or "") for m in messages if m["role"] != "tool")
    available = min(int(BUDGET * .38), max(0, BUDGET - used))
    if available < 64 * len(outputs):
        raise ValueError("本轮上下文已满，请缩短问题后继续")
    for m in outputs:
        m["content"] = tool_text(m["content"], available // len(outputs), entries)
    archive(owner, turn_id, entries)

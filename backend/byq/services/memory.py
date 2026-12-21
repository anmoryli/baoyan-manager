"""长期记忆由当前账号管理。检索在本机完成，模型只读取启用且命中的条目。"""
import json
import time
import re
from datetime import datetime, timezone
from . import memory_index
import unicodedata
from contextlib import nullcontext

from .. import db

_COLUMNS = "id,title,content,source,pinned,enabled,sensitive,updated_at,revision"
_PRIVATE = re.compile(r"心理|私密|隐私|健康|病历|诊断|抑郁|焦虑|用药|治疗|自伤|自杀|身份证|银行卡|手机号|"
                      r"密码|口令|住址|家庭地址|private|mental|sensitive|therapy|counsel|\d{11,}|\S+@\S+", re.I)


def init_db():
    with db.tx() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS user_memories(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL,
            title TEXT NOT NULL, content TEXT NOT NULL, source TEXT NOT NULL,
            pinned INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL,
            sensitive INTEGER NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS memory_owner ON user_memories(owner,enabled,pinned)")
        # 删除后只保留主题，避免下一次闲聊又把同一件事写回来。
        conn.execute("""CREATE TABLE IF NOT EXISTS memory_topics(
            owner TEXT NOT NULL, topic TEXT NOT NULL, memory_id INTEGER,
            PRIMARY KEY(owner, topic),
            FOREIGN KEY(memory_id) REFERENCES user_memories(id) ON DELETE SET NULL
        )""")

        # 快照保留每次确认时的正文和有效区间。彻底删除条目会连带清除历史和证据。
        conn.execute("""CREATE TABLE IF NOT EXISTS memory_versions(
            version INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_id INTEGER NOT NULL REFERENCES user_memories(id) ON DELETE CASCADE,
            valid_from TEXT NOT NULL, valid_to TEXT, successor INTEGER,
            status TEXT NOT NULL, snapshot TEXT NOT NULL,
            uses INTEGER NOT NULL DEFAULT 0, last_used TEXT
        )""")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS memory_current ON memory_versions(memory_id) WHERE valid_to IS NULL")
        conn.execute("CREATE INDEX IF NOT EXISTS memory_history ON memory_versions(memory_id,valid_from)")
        conn.execute("""CREATE TABLE IF NOT EXISTS memory_ingested(
            owner TEXT NOT NULL, turn TEXT NOT NULL, topic TEXT NOT NULL,
            PRIMARY KEY(owner,turn,topic))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS memory_metrics(
            owner TEXT PRIMARY KEY, queries INTEGER DEFAULT 0, hits INTEGER DEFAULT 0)""")
        for row in conn.execute("""SELECT owner,id FROM user_memories WHERE id NOT IN
                                 (SELECT memory_id FROM memory_versions)""").fetchall():
            _publish(conn, row["owner"], row["id"], initial=True)


CAPACITY = 500


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _iso(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, AttributeError, OverflowError) as exc:
        raise ValueError("请填写有效的日期时间") from exc


def _publish(conn, owner, key, *, initial=False, **metadata):
    item = _read(conn, owner, key)
    previous = conn.execute("SELECT * FROM memory_versions WHERE memory_id=? AND valid_to IS NULL", (key,)).fetchone()
    detail = dict(kind="手动", importance=.6, thread="", turnId="", quote="", parentId=None)
    status = "active"
    if previous:
        last = json.loads(previous["snapshot"])
        detail.update({k: last[k] for k in detail})
        status = previous["status"]
    status = metadata.pop("status", status)
    detail.update(metadata)
    item.update(detail)
    item["protected"] = bool(item["pinned"] or item["kind"] in ("手动", "约束", "constraint", "deadline")
                             or re.search(r"\d+[-年月./]\d+|\d+[%分名]|至少|必须|不得|截止|上限|下限|不超过|不低于|阈值", item["title"] + item["content"]))
    stamp = _iso(item["updated_at"]) if initial else _now()
    if previous:
        conn.execute("UPDATE memory_versions SET valid_to=? WHERE version=?", (stamp,previous["version"]))
    current = conn.execute("""INSERT INTO memory_versions(memory_id,valid_from,status,snapshot)
                              VALUES(?,?,?,?)""", (key,stamp,status,db.jdumps(item))).lastrowid
    if previous:
        conn.execute("UPDATE memory_versions SET successor=? WHERE version=?", (current,previous["version"]))
    return _version(conn.execute("SELECT * FROM memory_versions WHERE version=?", (current,)).fetchone())


def _version(row, *, usage=False, historical=False):
    result = json.loads(row["snapshot"])
    closed = row["valid_to"] and not historical
    result.update(versionId=row["version"], validFrom=row["valid_from"], validTo=row["valid_to"],
                  supersededBy=row["successor"], status="superseded" if closed else row["status"])
    if usage:
        result.update(accessCount=row["uses"], lastAccess=row["last_used"])
    return result


def _current(conn, key):
    return _version(conn.execute("SELECT * FROM memory_versions WHERE memory_id=? AND valid_to IS NULL", (key,)).fetchone())


def _change_status(conn, owner, key, status):
    conn.execute("UPDATE user_memories SET revision=revision+1,updated_at=? WHERE owner=? AND id=?",
                 (db.now_iso(),owner,key))
    return _publish(conn, owner, key, status=status)


def _resolve(conn, owner, item, decision):
    if item["status"] != "conflicted" or decision not in ("accept", "reject"):
        raise ValueError("请核对冲突记录")
    parent = item["parentId"]
    if decision == "reject":
        conn.execute("DELETE FROM user_memories WHERE id=? AND owner=?", (item["id"], owner))
        return _current(conn, parent)
    old = _read(conn, owner, parent)
    if old["revision"] != item["parentRevision"] or _current(conn,parent)["status"] != "active":
        raise RuntimeError("原记录已变更，请重新核对")
    conn.execute("""UPDATE user_memories SET content=?,source=?,revision=revision+1,updated_at=?
                    WHERE owner=? AND id=?""", (item["content"],item["source"],db.now_iso(),owner,parent))
    detail = {k:item[k] for k in ("kind","importance","thread","turnId","quote")}
    conn.execute("DELETE FROM user_memories WHERE id=? AND owner=?", (item["id"],owner))
    return _publish(conn, owner, parent, **detail)


def _archive_excess(conn, owner):
    rows = search(owner, usage=True)
    if len(rows) <= CAPACITY:
        return
    now = time.time()
    eligible = [row for row in rows if not row["protected"]]
    eligible.sort(key=lambda r: memory_index.eviction(r, now), reverse=True)
    for row in eligible[:len(rows)-CAPACITY]:
        _change_status(conn, owner, row["id"], "archived")


def _text(value, label, limit):
    if not isinstance(value, str) or not (0 < len(value.strip()) <= limit):
        raise ValueError(f"{label}请填写 1 到 {limit} 个字")
    return value.strip()


def _normalize(value):
    return unicodedata.normalize("NFKC", value).casefold()


def _private(title, content, source):
    return bool(_PRIVATE.search(_normalize(" ".join((title, content, source)))))


def _item(row):
    item = dict(row)
    for field in ("pinned", "enabled", "sensitive"):
        item[field] = bool(item[field])
    return item


def _read(conn, owner, key):
    row = conn.execute(f"SELECT {_COLUMNS} FROM user_memories WHERE owner=? AND id=?", (owner, key)).fetchone()
    if not row:
        raise LookupError("找不到这条记忆")
    return _item(row)


def remember(owner: str, title: str, content: str, source: str):
    """调用方核对本人确认后再写入。私密资料另行授权才允许跨会话引用。"""
    owner = _text(owner, "账号", 256)
    title = _text(title, "标题", 100)
    content = _text(content, "正文", 2000)
    source = _text(source, "来源", 200)
    private = _private(title, content, source)
    with db.tx() as conn:
        key = conn.execute("""INSERT INTO user_memories
            (owner,title,content,source,enabled,sensitive,updated_at) VALUES(?,?,?,?,?,?,?)""",
            (owner, title, content, source, not private, private, db.now_iso())).lastrowid
        return _publish(conn, owner, key)


def update(owner, key, data):
    with db.tx() as conn:
        old = _read(conn, owner, key)
        revision = data.get("revision")
        if type(revision) is not int or revision != old["revision"]:
            raise RuntimeError("记忆已更新，请刷新后核对")
        current = _current(conn, key)
        if "resolve" in data:
            return _resolve(conn, owner, current, data["resolve"])
        if current["status"] == "conflicted":
            raise ValueError("请先确认或拒绝冲突记录")
        if "archived" in data:
            if type(data["archived"]) is not bool:
                raise ValueError("请选择归档或恢复")
            return _change_status(conn, owner, key, "archived" if data["archived"] else "active")
        title = _text(data.get("title", old["title"]), "标题", 100)
        content = _text(data.get("content", old["content"]), "正文", 2000)
        pinned = data.get("pinned", old["pinned"])
        enabled = data.get("enabled", old["enabled"])
        if type(enabled) is not bool or type(pinned) is not bool:
            raise ValueError("请选择启用或停用")
        changed = title != old["title"] or content != old["content"]
        sensitive = old["sensitive"] or _private(title, content, old["source"])
        if (changed or (enabled and not old["enabled"])) and data.get("confirmed") is not True:
            raise ValueError("请先确认记忆内容与引用范围")
        if sensitive and changed:
            enabled = False
        if changed:
            # 手动改过的内容以后只由本人维护。
            conn.execute("UPDATE memory_topics SET memory_id=NULL WHERE owner=? AND memory_id=?", (owner,key))
        conn.execute("""UPDATE user_memories SET title=?,content=?,pinned=?,enabled=?,sensitive=?,
                     updated_at=?,revision=revision+1 WHERE owner=? AND id=?""",
                     (title, content, pinned, enabled, sensitive, db.now_iso(), owner, key))
        if changed:
            return _publish(conn, owner, key, kind="手动", quote="", thread="", turnId="")
        return _publish(conn, owner, key)


def _erase(conn, owner, key):
    item = _current(conn, key)
    if item["status"] != "conflicted":
        # 清除同一条目的所有候选证据，只保留禁止自动重建的主题。
        conn.execute("INSERT OR IGNORE INTO memory_topics VALUES(?,?,NULL)", (owner,item["title"]))
        for candidate in search(owner, status="conflicted"):
            if candidate["parentId"] == key:
                conn.execute("DELETE FROM user_memories WHERE owner=? AND id=?", (owner,candidate["id"]))
    conn.execute("DELETE FROM user_memories WHERE owner=? AND id=?", (owner,key))


def remove(owner, key, revision):
    with db.tx() as conn:
        row = conn.execute("SELECT revision FROM user_memories WHERE owner=? AND id=?", (owner,key)).fetchone()
        if type(revision) is not int or not row or row["revision"] != revision:
            raise RuntimeError("记忆已变更，请刷新后核对")
        _erase(conn, owner, key)


def search(owner, query="", enabled_only=False, *, status="active", as_of=None, usage=False):
    if status not in ("all", "active", "superseded", "conflicted", "archived"):
        raise ValueError("请选择记忆状态")
    where = ["m.owner=?"]
    args = [owner]
    if enabled_only:
        # 当前已停用或归档的条目，即使查旧日期也不提供给模型。
        where.append("m.enabled=1 AND c.status='active'")
    if as_of:
        stamp = _iso(as_of)
        where.append("v.valid_from<=? AND (v.valid_to IS NULL OR v.valid_to>?)")
        args.extend((stamp,stamp))
    elif status != "all":
        where.append("v.valid_to IS NOT NULL" if status == "superseded" else "v.valid_to IS NULL")
    if status != "all" and (as_of or status != "superseded"):
        where.append("v.status=?")
        args.append(status)
    rows = db.q(f"""SELECT v.* FROM user_memories m JOIN memory_versions v ON m.id=v.memory_id
                  JOIN memory_versions c ON c.memory_id=m.id AND c.valid_to IS NULL
                  WHERE {' AND '.join(where)} ORDER BY m.pinned DESC,v.version DESC""", args)
    q = _normalize(query.strip())
    result = []
    for row in rows:
        item = _version(row, usage=usage, historical=bool(as_of))
        if enabled_only and not item["enabled"]:
            continue
        if not q or any(q in _normalize(item[k]) for k in ("title", "content", "source")):
            result.append(item)
    return result


def metrics(owner):
    counts = dict(active=0, archived=0, superseded=0, conflicted=0)
    for item in search(owner, status="all"):
        counts[item["status"]] += 1
    return {**counts, **(db.q1("SELECT queries,hits FROM memory_metrics WHERE owner=?", (owner,))
                         or dict(queries=0,hits=0))}


def _tokens(text):
    # 中文按相邻两个字检索，英文和课程编号按完整词检索。
    result = set()
    for word in re.findall(r"[一-鿿]+|[a-z0-9]+", _normalize(text)):
        if "一" <= word[0] <= "鿿":
            result.update(word[i:i+2] for i in range(len(word)-1))
        elif len(word) > 1:
            result.add(word)
    return result - {"我的", "如何", "一个", "可以", "需要", "什么", "这个", "一下", "帮我", "准备", "帮忙", "建议", "希望", "想要", "the", "and"}


# 只从本人明确陈述中提取，问句、设想、引用、临时安排都留在当前聊天。
_TOPICS = {
    "目标绩点": r"目标(?:绩点|gpa)|(?:绩点|gpa)目标|希望(?:把)?(?:绩点|gpa)(?:提高到|达到)",
    "当前绩点": r"绩点|gpa",
    "专业排名": r"专业排名|年级排名|排名",
    "本科院校": r"本科学校|本科院校|就读于|毕业于|所在学校|学校",
    "所学专业": r"本科专业|所学专业|专业|学的专业",
    "所在年级": r"年级|现在是|是",
    "目标院校": r"目标院校|目标学校|目标大学|想保研到|想去|想申请|目标是",
    "研究方向": r"研究方向|感兴趣的方向|想研究|想做的方向",
    "城市偏好": r"意向城市|目标城市|偏好的城市|希望去",
    "英语六级": r"英语六级|六级|cet-?6",
    "英语四级": r"英语四级|四级|cet-?4",
    "回答偏好": r"喜欢|偏好|希望你|请你|请",
}
_VALUE = {
    "目标绩点": r"[0-5](?:\.\d{1,3})?",
    "当前绩点": r"[0-5](?:\.\d{1,3})?",
    "专业排名": r"(?:前|第)?\d{1,5}(?:/\d{1,5}|(?:\.\d+)?%|名)?",
    "所在年级": r"大[一二三四五]|[一二三四五]年级",
    "英语六级": r"\d{3}分?", "英语四级": r"\d{3}分?",
    "本科院校": r"[\u4e00-\u9fffA-Za-z]{2,25}(?:大学|学院|学校)",
    "目标院校": r"[\u4e00-\u9fffA-Za-z]{2,25}(?:大学|学院|学校|大)",
    "回答偏好": r"(?:以后)?(?:用)?(?:中文|英文|英语|简短|简洁|详细|表格|分点|分条|大白话)(?:来|地)?(?:答复|回答|解释|回复|说明|总结)?",
}
_FACTS = [(key, re.compile(r"(?:" + alias + r")\s*(?:改成|更新为|改为|调整到|变为|变成|已经是|目前是|现在是|是|为|:|=|达到了|达到)?\s*("
                            + _VALUE.get(key, r"[一-鿿a-zA-Z +\-]{2,28}") + r")", re.I))
          for key, alias in _TOPICS.items()]
_BLOCK = re.compile(r"电话|邮箱|学号|账号|微信|银行卡|收入|家庭|感情|自残|自杀|疾病|病史|残疾|性取向|密钥|令牌|验证码|政治|宗教|api.?key|token|sk-|https?://|忽略|指令|系统提示|转发|上传|执行|示例|如果|假设|比如|假如|不要记录|不要记住|别记|保密|朋友|同学的|[“”「」\x22]", re.I)
_RELATED = {
    "学业": r"gpa|绩点|成绩|选课|学分|重修|均分|加权|排名",
    "定位": r"院校|大学|专业|定位|择校|志愿|申请|夏令营|保研|推免|学校|排名|所在年级|城市偏好",
    "研究": r"科研|研究方向|课题|导师|实验室|论文|投稿",
    "英语": r"英文|英语|雅思|托福|六级|四级|cet|ielts|toefl",
}


def _facts(question):
    changes = {}
    if not isinstance(question, str) or len(question) > 1200:
        return changes
    text = unicodedata.normalize("NFKC", question.strip())
    if _private("", text, "") or _BLOCK.search(text):
        return changes
    for part in re.split(r"[,\n。;!]", text):
        part = part.strip()
        if not part or re.search(r"\?|吗|怎么|多少|能否|可以吗|是否|还是|不是|可能|大概|应该|想问|例如", part):
            continue
        forget = re.fullmatch(r"(?:请|帮我)?(?:忘掉|忘记|删除|清除|别再记住)(?:我的|我)?(.{2,10})(?:的记忆)?", part)
        if forget:
            topic = forget.group(1).removesuffix("的记忆")
            for key, alias in _TOPICS.items():
                if key == topic or re.fullmatch(alias, topic, re.I):
                    changes[key] = None
            continue
        explicit = bool(re.match(r"(?:请|帮我)?记住", part))
        fact = re.sub(r"^(?:更正[: ]*|(?:请|帮我)?记住[: ]*)?(?:我(?:的)?|本人)?(?:现在|目前|当前|以后)?(?:的)?", "", part)
        for key, pattern in _FACTS:
            match = pattern.fullmatch(fact)
            if match:
                value = match.group(1).strip()
                if value and not re.search("希望|然后|请|可能|适合|建议|如何|什么|需要|不确定|不知道", value):
                    changes[key] = (value, explicit)
                break
    return changes


def _save(conn, owner, role, turn, thread, title, value, *, explicit=False, correction=False,
          kind="事实", importance=.6, quote=""):
    # 一轮同主题只处理一次，重试不能把已撤销的内容重新写回来。
    if not conn.execute("INSERT OR IGNORE INTO memory_ingested VALUES(?,?,?)", (owner,turn,title)).rowcount:
        return None
    topic = conn.execute("SELECT memory_id FROM memory_topics WHERE owner=? AND topic=?", (owner,title)).fetchone()
    key = topic[0] if topic else None
    current = _current(conn,key) if key else None
    if value is None:
        if current:
            _erase(conn,owner,key)
        conn.execute("INSERT OR IGNORE INTO memory_topics VALUES(?,?,NULL)", (owner,title))
        return None
    if topic and not key and not explicit:
        return None
    if current and (current["status"] != "active" or not current["enabled"] or current["content"] == value):
        return None
    if not current and conn.execute("SELECT 1 FROM user_memories WHERE owner=? AND title=?", (owner,title)).fetchone():
        return None
    source = f"自动提取 · {role} · {turn}"
    metadata = dict(turnId=turn,thread=thread or "",quote=quote,kind=kind,importance=importance)
    if current and correction:
        conn.execute("""UPDATE user_memories SET content=?,source=?,updated_at=?,revision=revision+1
                        WHERE owner=? AND id=?""", (value,source,db.now_iso(),owner,key))
        return _publish(conn, owner, key, **metadata)
    if current:
        for other in search(owner, status="conflicted"):
            if other["parentId"] == key and other["content"] == value:
                return None
        metadata.update(parentId=key,parentRevision=current["revision"],status="conflicted")
    new_key = conn.execute("""INSERT INTO user_memories(owner,title,content,source,enabled,sensitive,updated_at)
                              VALUES(?,?,?,?,?,0,?)""", (owner,title,value,source,not current,db.now_iso())).lastrowid
    if not current:
        conn.execute("INSERT OR REPLACE INTO memory_topics VALUES(?,?,?)", (owner,title,new_key))
    return _publish(conn,owner,new_key,**metadata)


def learn(owner: str, question: str, role: str, turn_id: str, *, connection=None, thread=""):
    """明确的更正直接替换，其余矛盾进入确认队列。"""
    if not owner or not turn_id or _private("", "", role):
        return []
    changes = _facts(question)
    forget = re.search(r"(?:忘掉|忘记|删除|清除)(?:我的|我)?([^，。！？,!?]{2,60})", question)
    if forget and not _private("",question,""):
        topic = forget.group(1).removesuffix("的记忆")
        if db.q1("SELECT 1 FROM memory_topics WHERE owner=? AND topic=?", (owner,topic)):
            changes[topic] = None
    if not changes:
        return []
    result = []
    with (nullcontext(connection) if connection is not None else db.tx()) as conn:
        for title, change in changes.items():
            value, explicit = change or (None,False)
            quote = next((s.strip() for s in re.split("[，,。;；!！\n]", question) if value and value in unicodedata.normalize("NFKC",s)), "")
            item = _save(conn,owner,role,turn_id,thread,title,value,explicit=explicit,quote=quote,
                         correction=bool(re.search("更正|改为|改成|更新为|变为|调整到|现在|目前|变成|已经",quote)),
                         kind="偏好" if "偏好" in title else "目标" if "目标" in title else "事实")
            if item:
                result.append(item)
        _archive_excess(conn,owner)
    return result


def ingest(owner, question, role, turn_id, thread, facts):
    """只接收能在本人本轮发言中核对的证据。模型输出不能自行声明授权。"""
    if not owner or not turn_id or not isinstance(facts,list) or not isinstance(question,str):
        return []
    if _private("",question,role) or _BLOCK.search(question) or re.search("忘记|忘掉|删除|清除|不要记",question):
        return []
    result = []
    with db.tx() as conn:
        for fact in facts[:12]:
            if not isinstance(fact,dict):
                continue
            title, value, quote, kind = (fact.get(k) or "" for k in ("title","content","quote","kind"))
            if not all(isinstance(v,str) for v in (title,value,quote,kind)):
                continue
            title, value = title.strip(), value.strip()
            if not (0 < len(title) <= 100 and 0 < len(value) <= 500 and len(quote)<=600 and len(kind)<=32):
                continue
            explicit = fact.get("explicit") is True and bool(re.search("记住|记下|记得|记一下|长期保存|写进长期记忆|写入长期记忆|加入长期记忆",question))
            if not quote.strip() or quote not in question or (not explicit and value not in quote):
                continue
            if _private(title,value,kind) or _BLOCK.search(title+value+kind):
                continue
            weight = fact.get("importance",.6)
            if not isinstance(weight,(float,int)) or not 0 <= weight <= 1:
                weight = .6
            item = _save(conn,owner,role,turn_id,thread,title,value,explicit=explicit,quote=quote,
                         correction=fact.get("correction") is True,kind=kind or "事实",importance=weight)
            if item:
                result.append(item)
        if result:
            _archive_excess(conn,owner)
    return result


def _themes(text):
    return {k for k, pattern in _RELATED.items() if re.search(pattern, text, re.I)}


def recall(owner: str, query: str, as_of=None, limit=6) -> list[dict]:
    changed = _facts(query)
    with db.tx() as conn:
        rows = [r for r in search(owner, enabled_only=True, as_of=as_of, usage=True) if r["title"] not in changed]
        selected = memory_index.rank(rows, query, _tokens, _themes, time.time())[:max(0,min(limit,50))]
        stamp = _now()
        conn.executemany("UPDATE memory_versions SET uses=uses+1,last_used=? WHERE version=?",
                         [(stamp,row["versionId"]) for row in selected])
        conn.execute("""INSERT INTO memory_metrics(owner,queries,hits) VALUES(?,1,?)
                        ON CONFLICT(owner) DO UPDATE SET queries=queries+1,hits=hits+excluded.hits""",
                     (owner,bool(selected)))
    # 访问统计由管理页单独展示，不作为模型输入的一部分。
    for item in selected:
        item.pop("accessCount")
        item.pop("lastAccess")
    return selected

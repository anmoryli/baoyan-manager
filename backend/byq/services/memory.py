"""长期记忆由当前账号管理。检索在本机完成，模型只读取启用且命中的条目。"""
import re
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
        return _read(conn, owner, key)


def update(owner, key, data):
    with db.tx() as conn:
        old = _read(conn, owner, key)
        revision = data.get("revision")
        if type(revision) is not int or revision != old["revision"]:
            raise RuntimeError("记忆已更新，请刷新后核对")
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
        return _read(conn, owner, key)


def remove(owner, key, revision):
    with db.tx() as conn:
        row = conn.execute("SELECT title FROM user_memories WHERE owner=? AND id=?", (owner,key)).fetchone()
        if row and row["title"] in _TOPICS:
            conn.execute("INSERT OR IGNORE INTO memory_topics VALUES(?,?,NULL)", (owner,row["title"]))
        if type(revision) is not int or not conn.execute(
            "DELETE FROM user_memories WHERE owner=? AND id=? AND revision=?", (owner, key, revision)
        ).rowcount:
            raise RuntimeError("记忆已变更，请刷新后核对")


def search(owner, query="", enabled_only=False):
    where = " AND enabled=1" if enabled_only else ""
    rows = db.q(f"""SELECT {_COLUMNS} FROM user_memories WHERE owner=?{where}
                    ORDER BY pinned DESC, updated_at DESC, id DESC""", (owner,))
    q = _normalize(query.strip())
    return [_item(r) for r in rows if not q or any(q in _normalize(r[k]) for k in ("title", "content", "source"))]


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


def learn(owner: str, question: str, role: str, turn_id: str, *, connection=None):
    """同主题只更新对应自动记忆。手工条目、已停用项和已删除主题由本人控制。"""
    if not owner or not turn_id or _private("", "", role):
        return []
    changes = _facts(question)
    result = []
    if not changes:
        return result
    with (nullcontext(connection) if connection is not None else db.tx()) as conn:
        for title, change in changes.items():
            topic = conn.execute("SELECT memory_id FROM memory_topics WHERE owner=? AND topic=?", (owner,title)).fetchone()
            key = topic[0] if topic else None
            old = _read(conn, owner, key) if key else None
            if change is None:
                if old:
                    conn.execute("DELETE FROM user_memories WHERE id=? AND owner=?", (key,owner))
                conn.execute("INSERT OR IGNORE INTO memory_topics VALUES(?,?,NULL)", (owner,title))
                continue
            value, explicit = change
            if topic and not key and not explicit:
                continue
            if old and (not old["enabled"] or old["title"] != title or old["content"] == value):
                continue
            if not old and conn.execute("SELECT 1 FROM user_memories WHERE owner=? AND title=?", (owner,title)).fetchone():
                continue
            source = f"自动提取 · {role} · {turn_id}"
            if old:
                conn.execute("""UPDATE user_memories SET content=?,source=?,updated_at=?,revision=revision+1
                              WHERE owner=? AND id=?""", (value,source,db.now_iso(),owner,key))
            else:
                key = conn.execute("INSERT INTO user_memories(owner,title,content,source,enabled,sensitive,updated_at) VALUES(?,?,?,?,1,0,?)",
                                   (owner,title,value,source,db.now_iso())).lastrowid
                conn.execute("INSERT OR REPLACE INTO memory_topics VALUES(?,?,?)", (owner,title,key))
            result.append(_read(conn,owner,key))
    return result


def _themes(text):
    return {k for k, pattern in _RELATED.items() if re.search(pattern, text, re.I)}


def recall(owner: str, query: str) -> list[dict]:
    """检索时优先置顶和直接命中，再按学业、定位等主题补齐同义问法。"""
    tokens = _tokens(query)
    themes = _themes(query)
    changed = _facts(query)
    ranked = []
    for row in search(owner, enabled_only=True):
        title, content = row["title"], row["content"]
        if title in changed:
            continue
        score = 3 * len(tokens & _tokens(title)) + len(tokens & _tokens(content))
        if not row["sensitive"]:
            score += 2 * len(themes & _themes(title + " " + content))
            if title == "回答偏好":
                score += 3
        if row["pinned"] or score:
            ranked.append((row["pinned"], score, row))
    ranked.sort(key=lambda item: item[:2], reverse=True)
    return [item[2] for item in ranked[:6]]

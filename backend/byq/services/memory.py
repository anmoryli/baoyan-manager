"""长期记忆由当前账号管理。检索在本机完成，模型只读取启用且命中的条目。"""
import re
import unicodedata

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
        conn.execute("""UPDATE user_memories SET title=?,content=?,pinned=?,enabled=?,sensitive=?,
                     updated_at=?,revision=revision+1 WHERE owner=? AND id=?""",
                     (title, content, pinned, enabled, sensitive, db.now_iso(), owner, key))
        return _read(conn, owner, key)


def remove(owner, key, revision):
    with db.tx() as conn:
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


def recall(owner: str, query: str) -> list[dict]:
    """置顶项优先，其余按标题与正文的匹配程度排序，限制送入对话的资料量。"""
    tokens = _tokens(query)
    ranked = []
    for row in search(owner, enabled_only=True):
        score = 3 * len(tokens & _tokens(row["title"])) + len(tokens & _tokens(row["content"]))
        if row["pinned"] or score:
            ranked.append((row["pinned"], score, row))
    ranked.sort(key=lambda item: item[:2], reverse=True)
    return [item[2] for item in ranked[:6]]

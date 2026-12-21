"""成长档案按登录账号隔离。每次批量保存共用一个事务。"""
import json
import re

from .. import db


def owner() -> str:
    account = db.get_setting("ops_user_id")
    if not account:
        # 仅测试夹具允许在模拟通过设备验证后使用独立账号。
        from flask import current_app, has_app_context
        if has_app_context() and current_app.testing:
            return "test-local"
        raise PermissionError("请先登录，再打开成长档案")
    return str(account)


def list_records(kind=None):
    sql = "SELECT id,kind,title,data,revision,updated_at FROM growth_records WHERE owner=?"
    args = [owner()]
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    rows = db.q(sql + " ORDER BY id DESC", args)
    for row in rows:
        row["data"] = json.loads(row["data"])
    return rows


def check_policy_refs(user):
    """自动调成绩工具时，和测算页面一样先核对引用的政策有没有变化。"""
    rows = db.q("SELECT id,kind,revision,data FROM growth_records WHERE owner=? AND kind IN ('studyRule','threshold','policy')", (user,))
    policies = {r["id"]: (r["revision"], json.loads(r["data"])) for r in rows if r["kind"] == "policy"}
    for row in rows:
        ref = json.loads(row["data"])
        if row["kind"] == "policy" or not ref.get("policyId"):
            continue
        rev, rule = policies.get(ref["policyId"], (None, {}))
        if not rule.get("active") or rev != ref.get("policyRevision"):
            raise ValueError("政策已变更，请重新核对计算依据")
        if rule.get("topic") and not rule.get("basis", "").strip():
            for _, other in policies.values():
                if (all(rule.get(k) == other.get(k) for k in ("school", "year", "topic"))
                        and rule.get("clause") != other.get("clause")):
                    raise ValueError("同主题条款有冲突，请先确认政策依据")


def save_batch(items):
    if not isinstance(items, list) or not items:
        raise ValueError("请先选择要保存的记录")
    result = []
    with db.tx() as conn:
        user, stamp = owner(), db.now_iso()
        for index, item in enumerate(items, 1):
            if not isinstance(item, dict):
                raise ValueError(f"第 {index} 行格式有误")
            kind, title, data = item.get("kind"), item.get("title"), item.get("data")
            if not isinstance(kind, str) or not re.fullmatch(r"[a-zA-Z][\w.-]{0,63}", kind):
                raise ValueError(f"第 {index} 行缺少有效类型")
            if not isinstance(title, str) or not title.strip() or not isinstance(data, dict):
                raise ValueError(f"第 {index} 行请补齐标题和内容")
            title = title.strip()
            raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
            key, rev = item.get("id"), item.get("revision")
            if key is None:
                # 两个窗口同时采纳同一条回答时，在写入事务内拦住第二次创建。
                if kind == "advice" and data.get("turnId") and conn.execute(
                    "SELECT 1 FROM growth_records WHERE owner=? AND kind='advice' AND json_extract(data,'$.turnId')=?",
                    (user, data["turnId"])).fetchone():
                    raise ValueError("这条回答已生成计划，请重新打开对话查看")
                key = conn.execute(
                    "INSERT INTO growth_records(owner,kind,title,data,updated_at) VALUES(?,?,?,?,?)",
                    (user, kind, title, raw, stamp)).lastrowid
                rev = 1
            else:
                # 把校验和写入放在一条语句里，旧页面和其他账号都改不到这条数据。
                if type(key) is not int or type(rev) is not int:
                    raise ValueError("请重新打开要修改的记录")
                changed = conn.execute(
                    """UPDATE growth_records SET title=?,data=?,updated_at=?,revision=revision+1
                       WHERE owner=? AND kind=? AND id=? AND revision=?""",
                    (title, raw, stamp, user, kind, key, rev))
                if not changed.rowcount:
                    raise RuntimeError(f"第 {index} 行已变更，请刷新后核对")
                rev += 1
            result.append(dict(id=key, kind=kind, title=title, data=data, revision=rev, updated_at=stamp))
    return result


def remove(key, revision):
    with db.tx() as conn:
        if type(revision) is not int or not conn.execute(
            "DELETE FROM growth_records WHERE owner=? AND id=? AND revision=?",
            (owner(), key, revision)
        ).rowcount:
            raise RuntimeError("记录已变更，请刷新后核对")


def undo_advice(report, goal_id, step):
    """只撤回当时创建且未再编辑的目标，不覆盖后续调整。"""
    if not isinstance(report, dict) or type(step) is not int or type(goal_id) is not int:
        raise ValueError("请选择已采纳的建议")
    with db.tx() as conn:
        user = owner()
        advice = db.q1("SELECT data FROM growth_records WHERE owner=? AND id=? AND kind='advice' AND revision=?",
                       (user, report.get("id"), report.get("revision")))
        goal = db.q1("SELECT data FROM growth_records WHERE owner=? AND id=? AND kind='goal' AND revision=1",
                     (user, goal_id))
        if not advice or not goal:
            raise RuntimeError("目标或建议已变更，请刷新后核对")
        data, source = json.loads(advice["data"]), json.loads(goal["data"])
        if (source.get("advice"), source.get("step")) != (report["id"], step) or step not in data["accepted"]:
            raise ValueError("这条目标和建议不匹配")
        data["accepted"].remove(step)
        conn.execute("DELETE FROM growth_records WHERE id=? AND owner=?", (goal_id, user))
        conn.execute("UPDATE growth_records SET data=?,revision=revision+1,updated_at=? WHERE id=? AND owner=?",
                     (db.jdumps(data), db.now_iso(), report["id"], user))

# -*- coding: utf-8 -*-
"""还原历史 AI 回答里的双重编码乱码。

服务器旧版把模型返回的 UTF-8 字节按 latin-1 拆成单字节再编码，
"中国"会存成 "ä¸­å½"。本脚本把这种乱码还原成正常中文。

用法：
    python repair_ai_encoding.py [--data-dir <数据目录>]

执行前会自动备份 data.db 到 backups 目录。只影响能按 latin-1 编码、
再按 UTF-8 解码成功的文字，正常中文不会被改坏。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sqlite3
from pathlib import Path


def repair_text(value):
    """递归还原字符串里的双重编码；无法还原的原样返回。"""
    if isinstance(value, str):
        try:
            return value.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return value
    if isinstance(value, list):
        return [repair_text(item) for item in value]
    if isinstance(value, dict):
        return {key: repair_text(item) for key, item in value.items()}
    return value


def repair_json_blob(blob: str) -> tuple[str, bool]:
    """还原 ai_events.data 这种 JSON 文本；不是合法 JSON 时按纯文本处理。"""
    try:
        obj = json.loads(blob)
    except json.JSONDecodeError:
        fixed = repair_text(blob)
        return fixed, fixed != blob
    fixed = repair_text(obj)
    if fixed == obj:
        return blob, False
    return json.dumps(fixed, ensure_ascii=False), True


def main() -> int:
    parser = argparse.ArgumentParser(description="还原 AI 回答里的双重编码乱码")
    parser.add_argument("--data-dir", default="", help="数据目录，默认取 APPDATA 下的保研全流程管理")
    args = parser.parse_args()

    if args.data_dir:
        data_dir = Path(args.data_dir)
    else:
        # 桌面端数据在 %APPDATA%\保研全流程管理；开发环境可用环境变量指定
        appdata = os.environ.get("APPDATA")
        data_dir = Path(appdata) / "保研全流程管理" if appdata else Path(__file__).resolve().parent / "data"
    db_path = data_dir / "data.db"
    if not db_path.exists():
        print(f"找不到数据库：{db_path}")
        return 2

    backup_dir = data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = backup_dir / f"data.db.bak-encoding-{stamp}"
    shutil.copy2(db_path, backup)
    print(f"已备份：{backup}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    changed_events = 0
    changed_msgs = 0
    try:
        rows = conn.execute("SELECT run_id, seq, data FROM ai_events").fetchall()
        for row in rows:
            fixed, changed = repair_json_blob(row["data"])
            if changed:
                conn.execute(
                    "UPDATE ai_events SET data=? WHERE run_id=? AND seq=?",
                    (fixed, row["run_id"], row["seq"]),
                )
                changed_events += 1
        msgs = conn.execute("SELECT id, answer FROM ai_messages").fetchall()
        for row in msgs:
            answer = row["answer"] or ""
            fixed = repair_text(answer)
            if fixed != answer:
                conn.execute("UPDATE ai_messages SET answer=? WHERE id=?", (fixed, row["id"]))
                changed_msgs += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"修复完成：ai_events {changed_events} 条，ai_messages {changed_msgs} 条")
    print(f"原库已更新：{db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""本地备份与恢复：数据库 + 材料原件。"""
from __future__ import annotations

import shutil
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

from .. import config, db


def _db_snapshot(dst: Path) -> None:
    src = sqlite3.connect(str(db.db_file()))
    out = sqlite3.connect(str(dst))
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()


def create_backup(dest: Path | None = None) -> dict:
    config.ensure_dirs()
    if dest is None:
        stamp = db.now_iso().replace(":", "").replace("-", "")[:15]
        dest = config.BACKUPS_DIR / f"保研备份-{stamp}.zip"
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = config.TMP_DIR / "backup-db.sqlite"
    _db_snapshot(tmp_db)
    count = 0
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp_db, "data.db")
        for p in config.MATERIALS_DIR.rglob("*"):
            if p.is_file():
                z.write(p, f"materials/{p.relative_to(config.MATERIALS_DIR).as_posix()}")
                count += 1
        if config.SOURCES_FILE.exists():
            z.write(config.SOURCES_FILE, "meta/sources.json")
    tmp_db.unlink(missing_ok=True)
    return {"ok": True, "path": str(dest), "file_name": dest.name, "size": dest.stat().st_size, "files": count, "created_at": db.now_iso()}


def restore(src: Path) -> dict:
    src = Path(src)
    if not src.exists():
        raise FileNotFoundError("备份文件不存在")
    work = config.TMP_DIR / "restore-work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        if "data.db" not in names:
            raise ValueError("这不是保研全流程管理的备份文件（缺少 data.db）")
        for n in names:
            if n.startswith("/") or ".." in Path(n).parts:
                raise ValueError("备份文件包含非法路径")
        z.extractall(work)
    pre = create_backup()
    db.close_all()
    # 替换数据库
    for suffix in ("-wal", "-shm"):
        Path(str(db.db_file()) + suffix).unlink(missing_ok=True)
    shutil.copyfile(work / "data.db", db.db_file())
    # 替换材料原件
    if (work / "materials").exists():
        shutil.rmtree(config.MATERIALS_DIR, ignore_errors=True)
        shutil.copytree(work / "materials", config.MATERIALS_DIR)
    config.ensure_dirs()
    db.init_db()
    # 从旧版恢复后，当前进程也要能打开智能体和长期记忆。
    from . import assistant_runtime, memory
    memory.init_db()
    assistant_runtime.init_db()
    shutil.rmtree(work, ignore_errors=True)
    return {"ok": True, "pre_restore_backup": pre["path"], "restored_from": str(src)}


def list_backups() -> list[dict]:
    config.ensure_dirs()
    out = []
    for p in sorted(config.BACKUPS_DIR.glob("*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
        out.append({"path": str(p), "file_name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime})
    return out


def auto_backup(keep: int = 5) -> dict | None:
    """启动时自动备份一次，保留最近 keep 份。"""
    try:
        res = create_backup()
    except Exception:
        return None
    items = list_backups()
    for old in items[keep:]:
        Path(old["path"]).unlink(missing_ok=True)
    return res


def _unused() -> Any:
    return config

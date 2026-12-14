"""Create the first admin account.

Credentials come from ``BYQ_OPS_ADMIN_USER`` / ``BYQ_OPS_ADMIN_PASSWORD``.
When the password is not configured, a random one is generated on first start,
written to ``instance/bootstrap_admin.json`` (mode 0600) and printed to stdout
exactly once.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from flask import Flask
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import get_db, transaction
from ..timeutil import utc_now_iso

BOOTSTRAP_FILENAME = "bootstrap_admin.json"
DEV_CREDENTIALS_FILENAME = "dev_credentials.txt"


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def ensure_admin_user(app: Flask) -> None:
    instance_dir = Path(app.config["OPS_INSTANCE_DIR"])
    instance_dir.mkdir(parents=True, exist_ok=True)
    bootstrap_path = instance_dir / BOOTSTRAP_FILENAME
    dev_credentials_path = instance_dir / DEV_CREDENTIALS_FILENAME

    username = app.config["OPS_ADMIN_USER"]
    password = app.config.get("OPS_ADMIN_PASSWORD")
    generated = False

    if not password:
        if bootstrap_path.is_file():
            try:
                stored = json.loads(bootstrap_path.read_text(encoding="utf-8"))
                username = stored.get("username") or username
                password = stored.get("password")
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"无法读取 {bootstrap_path}: {exc}") from exc
        else:
            password = secrets.token_urlsafe(18)
            generated = True
            _write_private(
                bootstrap_path,
                json.dumps(
                    {
                        "username": username,
                        "password": password,
                        "created_at": utc_now_iso(),
                        "note": "首次启动自动生成的管理员凭据，仅供本地/集成测试使用；生产环境请改用环境变量。",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
            )
            _write_private(
                dev_credentials_path,
                "保研全流程管理 · 运营后台（本地/集成测试凭据）\n"
                f"管理后台登录地址: /admin/login\n"
                f"用户名: {username}\n"
                f"密码: {password}\n"
                f"生成时间: {utc_now_iso()}\n"
                "客户端注册密钥 (enroll_key): 见项目根目录 .env 中的 BYQ_OPS_ENROLL_KEY\n",
            )
    elif bootstrap_path.is_file():
        print(
            "[byq-ops] 提示: 已设置 BYQ_OPS_ADMIN_PASSWORD，"
            f"{bootstrap_path} 中的密码不再生效。",
            flush=True,
        )

    if not password:
        raise RuntimeError("未配置管理员密码，且无法从 bootstrap_admin.json 读取。")

    with app.app_context():
        db = get_db()
        with transaction(db):
            row = db.execute(
                "SELECT id, password_hash FROM admin_users WHERE username = ?", (username,)
            ).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO admin_users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), utc_now_iso()),
                )
            elif not check_password_hash(row["password_hash"], password):
                db.execute(
                    "UPDATE admin_users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), row["id"]),
                )

    if generated:
        print(f"[byq-ops] 已创建初始管理员账号  用户名: {username}  密码: {password}", flush=True)
        print(f"[byq-ops] 凭据文件: {bootstrap_path}", flush=True)
        print(f"[byq-ops] 集成测试凭据: {dev_credentials_path}", flush=True)

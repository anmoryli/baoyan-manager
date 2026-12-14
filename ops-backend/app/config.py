"""Environment-driven configuration for the operations backend."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Mapping

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INSTANCE_DIR = BASE_DIR / "instance"

API_VERSION = "1"
DEFAULT_MAX_BODY_BYTES = 512 * 1024
DEFAULT_ENROLL_RATE_LIMIT = 20
DEFAULT_LOGIN_RATE_LIMIT = 5
DEFAULT_RATE_LIMIT_WINDOW = 60
DEFAULT_SESSION_LIFETIME_HOURS = 8


def load_dotenv(path: Path, override: bool = False) -> None:
    """Minimal ``.env`` loader (no dependency); existing env vars win by default."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not key or (not override and key in os.environ):
            continue
        os.environ[key] = value


def _int(env: Mapping[str, str], name: str, default: int, minimum: int = 1) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"环境变量 {name} 必须是整数，收到: {raw!r}") from exc
    if value < minimum:
        raise RuntimeError(f"环境变量 {name} 不能小于 {minimum}，收到: {value}")
    return value


def _flag(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _resolve_secret_key(instance_dir: Path, from_env: str | None) -> str:
    """Env var, else a persisted random key in the instance dir.

    Persisting matters: gunicorn runs several workers and sessions must stay
    valid across restarts.
    """
    if from_env:
        return from_env
    key_path = instance_dir / "secret_key"
    try:
        existing = key_path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    instance_dir.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_hex(32)
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return key_path.read_text(encoding="utf-8").strip()
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(generated + "\n")
    return generated


@dataclass(frozen=True)
class Settings:
    instance_dir: Path
    db_path: Path
    enroll_key: str | None
    admin_user: str
    admin_password: str | None
    secret_key: str
    trust_proxy: bool
    max_body_bytes: int
    enroll_rate_limit: int
    login_rate_limit: int
    rate_limit_window: int
    session_lifetime: timedelta

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env

        instance_dir = Path(env.get("BYQ_OPS_INSTANCE") or DEFAULT_INSTANCE_DIR).expanduser()
        raw_db = (env.get("BYQ_OPS_DB") or "").strip()
        db_path = Path(raw_db).expanduser() if raw_db else instance_dir / "ops.db"

        enroll_key = (env.get("BYQ_OPS_ENROLL_KEY") or "").strip() or None
        admin_user = (env.get("BYQ_OPS_ADMIN_USER") or "").strip() or "admin"
        admin_password = env.get("BYQ_OPS_ADMIN_PASSWORD") or None

        return cls(
            instance_dir=instance_dir,
            db_path=db_path,
            enroll_key=enroll_key,
            admin_user=admin_user,
            admin_password=admin_password,
            secret_key=_resolve_secret_key(instance_dir, (env.get("BYQ_OPS_SECRET_KEY") or "").strip() or None),
            trust_proxy=_flag(env, "BYQ_OPS_TRUST_PROXY"),
            max_body_bytes=_int(env, "BYQ_OPS_MAX_BODY_BYTES", DEFAULT_MAX_BODY_BYTES, minimum=1024),
            enroll_rate_limit=_int(env, "BYQ_OPS_ENROLL_RATE_LIMIT", DEFAULT_ENROLL_RATE_LIMIT),
            login_rate_limit=_int(env, "BYQ_OPS_LOGIN_RATE_LIMIT", DEFAULT_LOGIN_RATE_LIMIT),
            rate_limit_window=_int(env, "BYQ_OPS_RATE_LIMIT_WINDOW", DEFAULT_RATE_LIMIT_WINDOW),
            session_lifetime=timedelta(
                hours=_int(env, "BYQ_OPS_SESSION_LIFETIME_HOURS", DEFAULT_SESSION_LIFETIME_HOURS)
            ),
        )

"""SQLite access: one connection per request, WAL, foreign keys, migrations."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from flask import Flask, current_app, g

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
BUSY_TIMEOUT_MS = 30000


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection in autocommit mode (transactions are explicit)."""
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_db() -> sqlite3.Connection:
    conn = g.get("db")
    if conn is None:
        conn = g.db = connect(current_app.config["OPS_DB_PATH"])
    return conn


def close_db(_exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection | None = None) -> Iterator[sqlite3.Connection]:
    """Run a block inside ``BEGIN IMMEDIATE`` … ``COMMIT``."""
    conn = conn if conn is not None else get_db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:  # SQLite already rolled back (e.g. on a fatal error)
            pass
        raise
    else:
        conn.execute("COMMIT")


def split_statements(sql: str) -> list[str]:
    """Split a migration file into single statements (comments are dropped)."""
    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines(keepends=True):
        if not buffer and (not line.strip() or line.lstrip().startswith("--")):
            continue
        buffer.append(line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            statements.append(candidate.strip())
            buffer = []
    tail = "".join(buffer).strip()
    if tail:
        raise RuntimeError(f"迁移文件中存在不完整的 SQL 语句: {tail[:80]!r}")
    return statements


def _migration_files(directory: Path) -> list[tuple[int, Path]]:
    files: list[tuple[int, Path]] = []
    for path in sorted(directory.glob("*.sql")):
        prefix = path.name.split("_", 1)[0]
        if not prefix.isdigit():
            raise RuntimeError(f"迁移文件名必须以数字版本号开头: {path.name}")
        files.append((int(prefix), path))
    return files


def run_migrations(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply pending numbered migrations.  Safe to call on every start.

    The ``BEGIN IMMEDIATE`` plus a re-check inside the lock makes concurrent
    starts (several gunicorn workers) idempotent.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    from .timeutil import utc_now_iso

    applied_now: list[int] = []
    for version, path in _migration_files(directory):
        with transaction(conn):
            already = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?", (version,)
            ).fetchone()
            if already:
                continue
            for statement in split_statements(path.read_text(encoding="utf-8")):
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, path.name, utc_now_iso()),
            )
            applied_now.append(version)
    return applied_now


def _enable_wal(conn: sqlite3.Connection, attempts: int = 10) -> str:
    """Switch the database to WAL; retry while another process holds the lock."""
    mode = ""
    for attempt in range(attempts):
        try:
            mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        except sqlite3.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))
            continue
        if str(mode).lower() == "wal":
            return mode
    return mode


def init_app(app: Flask) -> None:
    db_path = Path(app.config["OPS_DB_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = connect(db_path)
    try:
        mode = _enable_wal(conn)
        if str(mode).lower() != "wal":
            app.logger.warning("SQLite 未能启用 WAL 模式（当前为 %s），并发写入性能会下降", mode)
        run_migrations(conn)
    finally:
        conn.close()

    app.teardown_appcontext(close_db)

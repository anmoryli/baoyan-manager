"""SQLite 访问层：连接管理、Schema、迁移与常用查询助手。"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import config

_local = threading.local()
_write_lock = threading.RLock()
_db_path: Path | None = None
_all_conns: list[sqlite3.Connection] = []
_conns_lock = threading.Lock()

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- 每个账号单独保存成长档案，修改时校验学生打开页面时看到的修订号。
CREATE TABLE IF NOT EXISTS growth_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  data TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_growth_owner ON growth_records(owner, kind, id);

CREATE TABLE IF NOT EXISTS profile_fields (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual',
  source_version_id INTEGER,
  source_excerpt TEXT DEFAULT '',
  source_location TEXT DEFAULT '',
  confidence REAL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stage TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  due_date TEXT,
  sort_order INTEGER NOT NULL DEFAULT 0,
  is_custom INTEGER NOT NULL DEFAULT 0,
  application_id INTEGER,
  notice_id INTEGER,
  link_url TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  school TEXT DEFAULT '',
  college TEXT DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'grad_school',
  region TEXT DEFAULT '',
  tags TEXT DEFAULT '[]',
  disciplines TEXT DEFAULT '[]',
  list_url TEXT NOT NULL,
  config TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  is_builtin INTEGER NOT NULL DEFAULT 1,
  last_checked_at TEXT,
  last_success_at TEXT,
  last_status TEXT DEFAULT 'never',
  last_error TEXT DEFAULT '',
  etag TEXT,
  last_modified TEXT,
  item_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT,
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  school TEXT DEFAULT '',
  college TEXT DEFAULT '',
  program TEXT DEFAULT '',
  year INTEGER,
  category TEXT DEFAULT '通知公告',
  region TEXT DEFAULT '',
  disciplines TEXT DEFAULT '[]',
  published_at TEXT,
  apply_start TEXT,
  apply_end TEXT,
  deadline_time_note TEXT DEFAULT '',
  conditions TEXT DEFAULT '[]',
  materials TEXT DEFAULT '[]',
  entry_url TEXT DEFAULT '',
  raw_text TEXT DEFAULT '',
  summary TEXT DEFAULT '',
  content_hash TEXT DEFAULT '',
  fetched_at TEXT,
  link_status TEXT DEFAULT 'ok',
  in_list INTEGER DEFAULT 1,
  duplicate_of INTEGER,
  favorite INTEGER DEFAULT 0,
  is_aggregator INTEGER DEFAULT 0,
  supersedes_id INTEGER,
  change_flag TEXT DEFAULT '',
  stage TEXT DEFAULT '',
  body_note TEXT DEFAULT '',
  relevant INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_notices_school ON notices(school);
CREATE INDEX IF NOT EXISTS idx_notices_pub ON notices(published_at);
CREATE INDEX IF NOT EXISTS idx_notices_end ON notices(apply_end);

CREATE TABLE IF NOT EXISTS notice_revisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notice_id INTEGER NOT NULL,
  fetched_at TEXT NOT NULL,
  content_hash TEXT DEFAULT '',
  title TEXT DEFAULT '',
  diff TEXT DEFAULT '',
  changes TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS schools (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  region TEXT DEFAULT '',
  tags TEXT DEFAULT '[]',
  website TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS colleges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  UNIQUE(school_id, name)
);

CREATE TABLE IF NOT EXISTS programs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  college_id INTEGER NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  discipline TEXT DEFAULT '',
  UNIQUE(college_id, name)
);

CREATE TABLE IF NOT EXISTS materials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT DEFAULT '其他',
  scope_type TEXT NOT NULL DEFAULT 'general',
  notes TEXT DEFAULT '',
  current_version_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS material_scopes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
  school_id INTEGER NOT NULL,
  college_id INTEGER,
  program_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_ms_material ON material_scopes(material_id);

CREATE TABLE IF NOT EXISTS material_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
  version_no INTEGER NOT NULL,
  file_path TEXT NOT NULL,
  original_name TEXT NOT NULL,
  ext TEXT NOT NULL,
  size INTEGER NOT NULL,
  page_count INTEGER,
  sha256 TEXT DEFAULT '',
  text_content TEXT DEFAULT '',
  ocr_used INTEGER DEFAULT 0,
  text_meta TEXT DEFAULT '{}',
  converted_path TEXT DEFAULT '',
  converted_at TEXT,
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
  batch TEXT NOT NULL,
  year INTEGER,
  status TEXT NOT NULL DEFAULT '准备中',
  title TEXT DEFAULT '',
  notice_id INTEGER,
  apply_start TEXT,
  deadline TEXT,
  entry_url TEXT DEFAULT '',
  notes TEXT DEFAULT '',
  layout TEXT NOT NULL DEFAULT '{}',
  max_total_pages INTEGER,
  archived INTEGER DEFAULT 0,
  outcome TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_fields (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  label TEXT NOT NULL,
  value TEXT DEFAULT '',
  required INTEGER DEFAULT 0,
  hint TEXT DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS application_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  material_id INTEGER,
  version_id INTEGER,
  label TEXT NOT NULL,
  required INTEGER DEFAULT 1,
  format_req TEXT DEFAULT '',
  naming_rule TEXT DEFAULT '',
  max_size_mb REAL,
  max_pages INTEGER,
  page_range TEXT DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0,
  locked INTEGER DEFAULT 0,
  status TEXT DEFAULT 'ready',
  note TEXT DEFAULT '',
  missing_reason TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS application_exports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  mode TEXT NOT NULL,
  file_path TEXT NOT NULL,
  file_name TEXT DEFAULT '',
  page_count INTEGER,
  item_count INTEGER,
  created_at TEXT NOT NULL,
  meta TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER,
  notice_id INTEGER,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  starts_at TEXT NOT NULL,
  ends_at TEXT,
  is_official INTEGER DEFAULT 1,
  done INTEGER DEFAULT 0,
  remind_offsets TEXT DEFAULT '[1440, 60]',
  remind_enabled INTEGER DEFAULT 1,
  source_url TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_start ON events(starts_at);

CREATE TABLE IF NOT EXISTS reminder_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id INTEGER NOT NULL,
  offset_minutes INTEGER NOT NULL,
  scheduled_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER DEFAULT 0,
  sent_at TEXT,
  error TEXT DEFAULT '',
  dedupe_key TEXT NOT NULL UNIQUE,
  next_attempt_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  host TEXT DEFAULT '', port INTEGER DEFAULT 465, security TEXT DEFAULT 'ssl',
  username TEXT DEFAULT '', from_name TEXT DEFAULT '', recipient TEXT DEFAULT '',
  enabled INTEGER DEFAULT 0, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  question TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running',
  answer TEXT DEFAULT '',
  model TEXT DEFAULT '',
  error TEXT DEFAULT '',
  parent_run_id TEXT,
  context TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_events (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  type TEXT NOT NULL,
  data TEXT NOT NULL,
  ts TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);

CREATE TABLE IF NOT EXISTS ai_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  question TEXT NOT NULL,
  answer TEXT NOT NULL,
  share_status TEXT NOT NULL DEFAULT 'pending',
  share_note TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  synced_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_recommendations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  school TEXT DEFAULT '', college TEXT DEFAULT '', program TEXT DEFAULT '', batch TEXT DEFAULT '',
  year INTEGER,
  hard_conditions TEXT DEFAULT '[]',
  missing_evidence TEXT DEFAULT '[]',
  match_reasons TEXT DEFAULT '[]',
  sources TEXT DEFAULT '[]',
  next_actions TEXT DEFAULT '[]',
  status TEXT DEFAULT '待核实',
  notice_id INTEGER,
  application_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consents (
  kind TEXT PRIMARY KEY,
  granted INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  reason TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  sent_at TEXT,
  error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sync_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  direction TEXT NOT NULL,
  summary TEXT DEFAULT '',
  fields TEXT DEFAULT '{}',
  ok INTEGER DEFAULT 1,
  detail TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS service_state (
  name TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
"""


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def set_db_path(path: Path) -> None:
    global _db_path
    _db_path = Path(path)
    if hasattr(_local, "conn"):
        try:
            _local.conn.close()
        except Exception:
            pass
        del _local.conn


def db_file() -> Path:
    return _db_path or config.DB_PATH


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        path = db_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        _local.conn = conn
        with _conns_lock:
            _all_conns.append(conn)
    return conn


def close_all() -> None:
    """关闭全部连接（恢复备份后使用）。"""
    with _conns_lock:
        for c in _all_conns:
            try:
                c.close()
            except Exception:
                pass
        _all_conns.clear()
    if hasattr(_local, "conn"):
        try:
            del _local.conn
        except Exception:
            pass


def init_db() -> None:
    conn = get_conn()
    with _write_lock:
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(notices)").fetchall()}
        if "body_note" not in cols:
            conn.execute("ALTER TABLE notices ADD COLUMN body_note TEXT DEFAULT ''")
        if "relevant" not in cols:
            conn.execute("ALTER TABLE notices ADD COLUMN relevant INTEGER DEFAULT 1")
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.execute("INSERT OR IGNORE INTO mail_settings(id, updated_at) VALUES(1, ?)", (now_iso(),))
        for kind in ("profile", "ai_chat"):
            conn.execute("INSERT OR IGNORE INTO consents(kind, granted, updated_at) VALUES(?, 0, ?)", (kind, now_iso()))
        conn.commit()


@contextmanager
def tx():
    """写事务：串行化写入，避免并发写冲突。"""
    conn = get_conn()
    with _write_lock:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def q(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    cur = get_conn().execute(sql, tuple(params))
    return [dict(r) for r in cur.fetchall()]


def q1(sql: str, params: Iterable[Any] = ()) -> dict | None:
    cur = get_conn().execute(sql, tuple(params))
    row = cur.fetchone()
    return dict(row) if row else None


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    with tx() as conn:
        cur = conn.execute(sql, tuple(params))
        return cur.lastrowid or 0


def executemany(sql: str, seq: Iterable[Iterable[Any]]) -> None:
    with tx() as conn:
        conn.executemany(sql, [tuple(s) for s in seq])


def get_setting(key: str, default: Any = None) -> Any:
    row = q1("SELECT value FROM settings WHERE key=?", (key,))
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def set_setting(key: str, value: Any) -> None:
    execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def jloads(value: Any, default: Any = None) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def jdumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)

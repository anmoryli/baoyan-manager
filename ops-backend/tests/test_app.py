"""Infrastructure: migrations, bootstrap credentials, config, helpers."""

from __future__ import annotations

import json
import os
import re
from conftest import check_private_file
from pathlib import Path

import pytest
from conftest import ADMIN_USER, ENROLL_KEY, fetch_all, login, make_env

from app import create_app
from app.api.ratelimit import RateLimiter
from app.config import Settings, load_dotenv
from app.db import connect, run_migrations, split_statements
from app.netutil import ip_prefix
from app.timeutil import to_beijing


def migration_versions():
    # 用实际迁移清单检查漏跑和重复执行。
    paths = (Path(__file__).parents[1] / "app/migrations").glob("*.sql")
    return sorted(int(p.name.split("_")[0]) for p in paths)


# -- database ---------------------------------------------------------------
def test_migrations_are_applied_and_idempotent(app, db_path):
    conn = connect(db_path)
    try:
        assert run_migrations(conn) == []
    finally:
        conn.close()
    versions = fetch_all(db_path, "SELECT version, name FROM schema_migrations ORDER BY version")
    assert [row[0] for row in versions] == migration_versions()
    tables = {row[0] for row in fetch_all(db_path, "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {
        "users",
        "profiles",
        "applications",
        "ai_messages",
        "sync_logs",
        "sync_state",
        "admin_users",
        "schema_migrations",
    } <= tables


def test_restarting_reuses_the_database(tmp_path):
    env = make_env(tmp_path)
    first = create_app(env=env)
    first.test_client().post(
        "/api/v1/enroll",
        json={"enroll_key": ENROLL_KEY, "client_id": "a" * 32, "app_version": "1.0.0"},
    )
    second = create_app(env=env)
    db_path = Path(second.config["OPS_DB_PATH"])
    assert fetch_all(db_path, "SELECT COUNT(*) FROM users") == [(1,)]
    assert fetch_all(db_path, "SELECT COUNT(*) FROM admin_users") == [(1,)]


def test_concurrent_startups_are_safe(tmp_path):
    """Several gunicorn workers may boot at the same time on a fresh database."""
    import threading

    env = make_env(tmp_path)
    errors: list[Exception] = []
    started = threading.Barrier(6)

    def start() -> None:
        try:
            started.wait(timeout=10)
            create_app(env=env)
        except Exception as exc:  # noqa: BLE001 - reported through `errors`
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    db_path = tmp_path / "instance" / "ops.db"
    assert fetch_all(db_path, "SELECT COUNT(*) FROM admin_users") == [(1,)]
    assert fetch_all(db_path, "SELECT COUNT(*) FROM schema_migrations") == [(len(migration_versions()),)]


def test_foreign_keys_are_enforced(app, db_path):
    conn = connect(db_path)
    try:
        with pytest.raises(Exception):
            conn.execute(
                "INSERT INTO profiles (user_id, region_pref, updated_at) VALUES ('u_missing', '[]', 'x')"
            )
    finally:
        conn.close()


def test_split_statements_keeps_semicolons_inside_strings():
    statements = split_statements(
        "-- comment\n"
        "CREATE TABLE t (a TEXT DEFAULT 'x;y');\n"
        "CREATE INDEX i ON t (a);  -- trailing comment\n"
    )
    assert len(statements) == 2
    assert statements[0].endswith("'x;y');")


# -- admin bootstrap --------------------------------------------------------
def test_bootstrap_creates_credentials_when_env_is_missing(tmp_path, capsys):
    env = make_env(tmp_path)
    env.pop("BYQ_OPS_ADMIN_PASSWORD")
    app = create_app(env=env)
    printed = capsys.readouterr().out

    instance = tmp_path / "instance"
    bootstrap_path = instance / "bootstrap_admin.json"
    dev_path = instance / "dev_credentials.txt"
    bootstrap = json.loads(bootstrap_path.read_text(encoding="utf-8"))
    password = bootstrap["password"]

    assert bootstrap["username"] == ADMIN_USER
    assert len(password) >= 16
    assert password in printed  # printed to stdout exactly once
    assert password in dev_path.read_text(encoding="utf-8")
    check_private_file(bootstrap_path)
    check_private_file(dev_path)

    assert login(app.test_client(), ADMIN_USER, password).status_code == 302
    assert login(app.test_client(), ADMIN_USER, "wrong").status_code == 401

    # A restart keeps the same credentials and does not print them again.
    capsys.readouterr()
    create_app(env=env)
    assert "密码" not in capsys.readouterr().out
    assert json.loads(bootstrap_path.read_text(encoding="utf-8"))["password"] == password


def test_env_password_overrides_bootstrap_file(tmp_path, capsys):
    env = make_env(tmp_path)
    env.pop("BYQ_OPS_ADMIN_PASSWORD")
    create_app(env=env)
    capsys.readouterr()

    env["BYQ_OPS_ADMIN_PASSWORD"] = "from-env-password"
    app = create_app(env=env)
    bootstrap_password = json.loads((tmp_path / "instance" / "bootstrap_admin.json").read_text(encoding="utf-8"))["password"]
    assert login(app.test_client(), ADMIN_USER, "from-env-password").status_code == 302
    assert login(app.test_client(), ADMIN_USER, bootstrap_password).status_code == 401


def test_secret_key_is_persisted_when_not_configured(tmp_path):
    env = make_env(tmp_path)
    env.pop("BYQ_OPS_SECRET_KEY")
    first = create_app(env=env)
    key_file = tmp_path / "instance" / "secret_key"
    assert key_file.read_text(encoding="utf-8").strip() == first.config["SECRET_KEY"]
    check_private_file(key_file)
    second = create_app(env=env)
    assert second.config["SECRET_KEY"] == first.config["SECRET_KEY"]


# -- configuration ----------------------------------------------------------
def test_settings_defaults(tmp_path, monkeypatch):
    import app.config as config_module

    for name in list(os.environ):
        if name.startswith("BYQ_OPS_"):
            monkeypatch.delenv(name, raising=False)
    # Keep the real instance directory out of the test run.
    monkeypatch.setattr(config_module, "DEFAULT_INSTANCE_DIR", tmp_path / "instance")

    settings = Settings.from_env()
    assert settings.db_path.name == "ops.db"
    assert settings.db_path.parent.name == "instance"
    assert settings.enroll_key is None
    assert settings.admin_user == "admin"
    assert settings.max_body_bytes == 512 * 1024
    assert settings.enroll_rate_limit == 20
    assert settings.login_rate_limit == 5
    assert settings.trust_proxy is False
    assert (tmp_path / "instance" / "secret_key").is_file()  # generated when not configured


def test_settings_from_env(tmp_path):
    settings = Settings.from_env(
        {
            "BYQ_OPS_INSTANCE": str(tmp_path),
            "BYQ_OPS_DB": str(tmp_path / "custom.db"),
            "BYQ_OPS_ENROLL_KEY": "k",
            "BYQ_OPS_ADMIN_USER": "ops",
            "BYQ_OPS_ADMIN_PASSWORD": "p",
            "BYQ_OPS_SECRET_KEY": "s",
            "BYQ_OPS_TRUST_PROXY": "true",
            "BYQ_OPS_ENROLL_RATE_LIMIT": "3",
        }
    )
    assert settings.db_path == tmp_path / "custom.db"
    assert settings.admin_user == "ops"
    assert settings.trust_proxy is True
    assert settings.enroll_rate_limit == 3


def test_load_dotenv_does_not_override_existing(monkeypatch, tmp_path):
    monkeypatch.setenv("BYQ_OPS_ADMIN_USER", "from-shell")
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        '# comment\nexport BYQ_OPS_ADMIN_USER="from-file"\nBYQ_OPS_ENROLL_KEY=abc123\n',
        encoding="utf-8",
    )
    load_dotenv(dotenv)
    assert os.environ["BYQ_OPS_ADMIN_USER"] == "from-shell"
    assert os.environ["BYQ_OPS_ENROLL_KEY"] == "abc123"


def test_forwarded_headers_are_ignored_by_default(client):
    for _ in range(20):
        assert (
            client.post(
                "/api/v1/enroll",
                json={"enroll_key": ENROLL_KEY, "client_id": "b" * 32, "app_version": "1.0.0"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            ).status_code
            == 200
        )
    # The limiter sees 127.0.0.1 for every request, so the 21st is blocked
    # even though the header claims a different client.
    response = client.post(
        "/api/v1/enroll",
        json={"enroll_key": ENROLL_KEY, "client_id": "b" * 32, "app_version": "1.0.0"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert response.status_code == 429


def test_trusted_proxy_uses_forwarded_address(tmp_path):
    env = make_env(tmp_path, BYQ_OPS_TRUST_PROXY="1")
    client = create_app(env=env).test_client()
    body = {"enroll_key": ENROLL_KEY, "client_id": "c" * 32, "app_version": "1.0.0"}
    for _ in range(20):
        assert client.post("/api/v1/enroll", json=body, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 200
    assert client.post("/api/v1/enroll", json=body, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 429
    assert client.post("/api/v1/enroll", json=body).status_code == 200

    # X-Forwarded-Proto makes the session cookie Secure.
    token = client.get("/admin/login", headers={"X-Forwarded-Proto": "https"}).get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', token).group(1)
    response = client.post(
        "/admin/login",
        data={"username": "opsadmin", "password": "ops-admin-password-123", "csrf_token": csrf},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert "Secure" in " ".join(response.headers.getlist("Set-Cookie"))


# -- helpers ----------------------------------------------------------------
def test_rate_limiter_counts_every_call():
    limiter = RateLimiter(limit=2, window_seconds=60)
    assert limiter.allow("ip") == (True, 0)
    assert limiter.allow("ip") == (True, 0)
    allowed, retry_after = limiter.allow("ip")
    assert allowed is False
    assert 1 <= retry_after <= 60
    assert limiter.allow("other") == (True, 0)


def test_rate_limiter_counts_only_failures():
    limiter = RateLimiter(limit=2, window_seconds=60)
    assert limiter.blocked("ip") == (False, 0)
    limiter.record_failure("ip")
    assert limiter.blocked("ip") == (False, 0)
    limiter.record_failure("ip")
    blocked, retry_after = limiter.blocked("ip")
    assert blocked is True
    assert 1 <= retry_after <= 60
    limiter.reset("ip")
    assert limiter.blocked("ip") == (False, 0)


def test_rate_limiter_window_expires(monkeypatch):
    import app.api.ratelimit as module

    clock = {"now": 1000.0}
    monkeypatch.setattr(module.time, "monotonic", lambda: clock["now"])
    limiter = RateLimiter(limit=1, window_seconds=60)
    assert limiter.allow("ip")[0] is True
    assert limiter.allow("ip")[0] is False
    clock["now"] += 61
    assert limiter.allow("ip")[0] is True


@pytest.mark.parametrize(
    "ip, expected",
    [
        ("203.0.113.42", "203.0.113.0/24"),
        ("127.0.0.1", "127.0.0.0/24"),
        ("2001:db8:abcd:1234::1", "2001:db8:abcd::/48"),
        ("::ffff:203.0.113.42", "203.0.113.0/24"),
        ("not-an-ip", None),
        (None, None),
    ],
)
def test_ip_prefix(ip, expected):
    assert ip_prefix(ip) == expected


def test_to_beijing():
    assert to_beijing("2026-12-11T02:00:00+00:00") == "2026-12-11 10:00:00"
    assert to_beijing("2026-12-11T10:00:00+08:00") == "2026-12-11 10:00:00"
    assert to_beijing("2026-12-11T02:00:00") == "2026-12-11 10:00:00"
    assert to_beijing(None) == "—"
    assert to_beijing("garbage") == "garbage"

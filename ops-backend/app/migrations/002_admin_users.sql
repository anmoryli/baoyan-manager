-- 002: admin accounts for the server-rendered operations UI.

CREATE TABLE admin_users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,                   -- werkzeug generate_password_hash
    created_at    TEXT NOT NULL,
    last_login_at TEXT
);

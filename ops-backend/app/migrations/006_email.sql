-- 登录只需要按邮箱找人，服务器保留带密钥的摘要。
ALTER TABLE users ADD COLUMN email_key TEXT;
CREATE UNIQUE INDEX idx_users_email ON users(email_key);

CREATE TABLE email_codes (
    email_key TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    issued INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    delivered INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE email_sends (ip_key TEXT NOT NULL, email_key TEXT NOT NULL, issued INTEGER NOT NULL);
CREATE INDEX idx_email_sends_time ON email_sends(issued);

-- 草稿保存为独立快照，发布历史只追加，回滚也有新的修订号。
CREATE TABLE ai_models (
 id INTEGER PRIMARY KEY, model TEXT NOT NULL, display_name TEXT NOT NULL,
 mode TEXT NOT NULL, secret BLOB NOT NULL, suffix TEXT NOT NULL,
 tested INTEGER DEFAULT 0, latency INTEGER, error TEXT DEFAULT ''
);
CREATE TABLE ai_versions (
 revision INTEGER PRIMARY KEY, model_id INTEGER REFERENCES ai_models(id),
 updated TEXT NOT NULL, actor TEXT NOT NULL
);
CREATE TABLE ai_calls (
 user_id TEXT NOT NULL, nonce TEXT NOT NULL, model_id INTEGER NOT NULL,
 started INTEGER NOT NULL, done INTEGER DEFAULT 0, PRIMARY KEY(user_id,nonce)
);
CREATE INDEX ai_time ON ai_calls(started);

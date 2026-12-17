# 保研全流程管理 · 运营后台（ops-backend）

「保研全流程管理」桌面客户端的**独立**运营后台：接收客户端可选同步的一小份脱敏文本，并提供中文管理界面。
本项目与桌面客户端完全分离：独立目录、独立数据库、独立管理员登录。

- 后端：Python 3.11 + Flask + SQLite（WAL）+ Jinja2 服务端渲染（无前端构建步骤）
- 同一个 Flask 应用提供两个面：
  - `/api/v1/...` —— 桌面客户端使用的 JSON API（契约见 [API.md](./API.md)）
  - `/admin/...` —— 运营人员使用的管理界面
  - `/healthz` —— 健康检查
- 客户端只会上传白名单内的脱敏文本，**不会**上传文件、OCR 文本、本地路径或邮箱凭据；服务端对白名单以外的所有字段一律拒绝。

## Windows 本机管理页

在完整工程中双击 `start-admin.cmd`，保留运行窗口，打开 [管理员登录](http://127.0.0.1:8766/admin/login)。使用现有管理员账号。默认生成的登录信息在 `instance/bootstrap_admin.json`，仅管理员保留。关闭运行窗口即可停止服务。

首页显示最近六条同步记录、授权统计和院校分布。点击失败卡片进入失败日志，点击删除申请卡片查看待处理用户。桌面端要连接同一台电脑上的服务，使用 `http://127.0.0.1:8766`。外部设备使用下方 Docker 和 HTTPS 部署流程。

## 目录结构

```
ops-backend/
├── app/
│   ├── __init__.py          # create_app 工厂、错误处理、安全响应头
│   ├── config.py            # 环境变量 → Settings
│   ├── db.py                # SQLite 连接、事务、迁移
│   ├── migrations/          # 编号 SQL 迁移（启动时自动、幂等执行）
│   ├── api/                 # /api/v1：校验（白名单）、鉴权、限流、路由
│   └── admin/               # /admin：登录、CSRF、查询、模板、样式
├── tests/                   # pytest
├── instance/                # 运行数据（已 gitignore）：数据库、凭据、本地证书
├── run_local.py             # 本地运行（waitress；HTTPS 或 --http）
├── wsgi.py                  # gunicorn 入口
├── Dockerfile / docker-compose.yml / Caddyfile
├── .env.example
├── API.md                   # 接口契约
└── requirements.txt / requirements-dev.txt
```

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BYQ_OPS_ENROLL_KEY` | 无 | **必填**。客户端注册用的共享密钥；未配置时 `/api/v1/enroll` 返回 `503 server_not_configured` |
| `BYQ_OPS_ADMIN_USER` | `admin` | 管理后台用户名 |
| `BYQ_OPS_ADMIN_PASSWORD` | 无 | 管理后台密码；未配置时首次启动自动生成（见下） |
| `BYQ_OPS_SECRET_KEY` | 自动 | Flask 会话签名密钥；未配置时在 `instance/secret_key` 中生成并持久化（0600） |
| `BYQ_OPS_INSTANCE` | `<项目>/instance` | 运行数据目录（数据库、bootstrap 凭据、本地证书） |
| `BYQ_OPS_DB` | `<instance>/ops.db` | SQLite 数据库文件 |
| `BYQ_OPS_TRUST_PROXY` | `0` | 位于反向代理之后时设为 `1`（信任一跳 `X-Forwarded-For` / `X-Forwarded-Proto`） |
| `BYQ_OPS_MAX_BODY_BYTES` | `524288` | 请求体上限（512 KB） |
| `BYQ_OPS_ENROLL_RATE_LIMIT` | `20` | 每 IP 每窗口的注册次数上限 |
| `BYQ_OPS_LOGIN_RATE_LIMIT` | `5` | 每 IP 每窗口的登录失败次数上限 |
| `BYQ_OPS_RATE_LIMIT_WINDOW` | `60` | 限流窗口（秒） |
| `BYQ_OPS_SESSION_LIFETIME_HOURS` | `8` | 管理后台会话有效期 |
| `BYQ_OPS_DOMAIN` | `localhost` | 仅 docker-compose 使用：Caddy 的站点域名 |

限流是**进程内**计数：gunicorn 2 个 worker 时实际阈值为 `配置值 × 2`。

## 本地运行（与桌面客户端集成测试）

```bash
cd ops-backend
~/.local/bin/uv venv --python 3.11 .venv
~/.local/bin/uv pip install --python .venv/bin/python -r requirements-dev.txt
```

准备注册密钥（任选其一）：在项目根目录写 `.env`（`run_local.py` 会自动加载，已有环境变量优先），
或直接导出环境变量：

```bash
export BYQ_OPS_ENROLL_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

### HTTPS（默认，推荐用于集成测试）

```bash
.venv/bin/python run_local.py
# 管理后台: https://127.0.0.1:8443/admin/login
# API 根路径: https://127.0.0.1:8443/api/v1/
```

- 首次运行会用 `cryptography` 生成本地 CA 和服务器证书（SAN：`127.0.0.1`、`localhost`、`::1`）：
  - `instance/local-ca.pem` —— **客户端应信任的 CA 证书**
  - `instance/local-ca.key` —— CA 私钥（仅本地保存，0600）
  - `instance/local-server.pem` / `instance/local-server.key` —— 服务器证书链与私钥
- 启动时会打印 CA 的 SHA-256 指纹，可用于客户端固定（pinning）。
- 证书即将过期（30 天内）时自动重新签发；`--force-new-cert` 强制重建 CA。
- 自检：`curl --cacert instance/local-ca.pem https://127.0.0.1:8443/healthz` → `{"ok": true}`
  （`curl -k` 跳过证书校验，仅用于快速检查）。

> 说明：waitress 3.x 本身不提供 TLS。这里由 `run_local.py` 在进程内用一个极小的线程化 TLS 前端
> （`run_local.py` 中的 `TLSProxy`）终止 TLS，再转发到仅监听 `127.0.0.1` 的 waitress 端口。
> HTTP 处理仍由 waitress 完成；该前端只用于本地联调，生产环境的 TLS 由 Caddy 终止。

### HTTP

```bash
.venv/bin/python run_local.py --http
# 管理后台: http://127.0.0.1:8080/admin/login
```

其他参数：`--host`、`--port`、`--threads`、`--force-new-cert`。

### 管理员凭据

- 设置了 `BYQ_OPS_ADMIN_PASSWORD` 时使用该密码（启动时同步到数据库）。
- 未设置时，**首次启动**会生成随机密码：
  - 在标准输出打印一次；
  - 写入 `instance/bootstrap_admin.json`（0600）；
  - 同时写入 `instance/dev_credentials.txt`（0600，gitignored），供集成测试人员查看。
- 之后的启动沿用 `bootstrap_admin.json` 中的凭据，不再打印。

## 部署（Docker Compose + Caddy）

```bash
cp .env.example .env        # 填写 BYQ_OPS_ENROLL_KEY / BYQ_OPS_ADMIN_PASSWORD / BYQ_OPS_SECRET_KEY / BYQ_OPS_DOMAIN
docker compose up -d --build
docker compose logs -f app
```

- `app`：gunicorn（2 worker × 4 线程），非 root 用户运行，数据卷 `/data`（数据库位于 `/data/ops.db`），
  镜像内置 `HEALTHCHECK`（`/healthz`）。
- `caddy`：自动 HTTPS，把 `BYQ_OPS_DOMAIN` 的 80/443 流量反代到 `app:8000`；
  证书由 Caddy 自动申请与续期（域名需已解析到服务器）。
- compose 中已为 `app` 设置 `BYQ_OPS_TRUST_PROXY=1`，以便正确识别客户端 IP 与 HTTPS。
- Caddy 另有 1 MB 的请求体外层限制；512 KB～1 MB 之间的请求由应用返回 JSON `413`。

生成密钥：

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # 注册密钥
python3 -c "import secrets; print(secrets.token_hex(32))"        # 会话密钥
```

## 轮换注册密钥（enroll key）

注册密钥只在 `/api/v1/enroll` 使用，已有令牌不会因为轮换而失效。

1. 生成新密钥并更新 `.env` 中的 `BYQ_OPS_ENROLL_KEY`。
2. 重启应用：`docker compose up -d`（本地：`run_local.py` 重新启动）。
3. 客户端改用新密钥；仍使用旧密钥的注册请求会得到 `401 invalid_enroll_key`。
4. （可选）若希望**强制所有客户端重新注册**，吊销全部现有令牌：

   ```bash
   docker compose exec app python -c "import sqlite3; c = sqlite3.connect('/data/ops.db'); c.execute(\"UPDATE users SET token_hash = lower(hex(randomblob(32)))\"); c.commit(); c.close()"
   ```

   之后所有客户端的 `/sync` 返回 `401 unauthorized`，客户端应重新 `enroll`（`user_id` 保持不变）。

## 清除用户数据（purge）

1. 登录 `/admin`，进入「用户」→ 点击用户 ID → 页面底部「清除该用户全部数据…」。
2. 确认页会列出将被删除的记录数；勾选确认框后点击「永久删除」。
   （确认页地址：`/admin/users/<user_id>/purge`，表单为带 CSRF 令牌的 POST。）
3. 将被永久删除：该用户记录、资料、申请、AI 问答、同步状态、同步日志。**不可恢复。**
4. 清除后客户端的令牌失效，再次同步会得到 `401`，客户端需重新 `enroll`（会得到新的 `user_id`）。

待处理的删除申请可在仪表盘「待处理的删除申请」或用户列表的「删除申请：已申请删除」筛选中查看。
用户通过 `/api/v1/delete-request` 申请删除后，服务端停止保存其新数据，但已有数据会保留到执行清除为止。

## 数据库与迁移

- SQLite，单文件（默认 `instance/ops.db`），WAL 模式，外键约束开启。
- 表：`users`、`profiles`、`applications`、`ai_messages`、`sync_logs`、`sync_state`、`admin_users`、`schema_migrations`。
- 迁移文件位于 `app/migrations/NNN_*.sql`，按编号顺序在**启动时**自动执行；
  已应用的版本记录在 `schema_migrations` 中，重复启动不会重复执行（并发启动也安全）。
- 备份：停止应用后复制 `instance/ops.db`（或使用 `sqlite3 instance/ops.db ".backup backup.db"`）。

## 测试

```bash
.venv/bin/python -m pytest -q
```

覆盖：注册（成功 / 失败 / 轮换 / 限流）、同步（正常路径、白名单拒绝、授权门控、枚举与长度、
令牌鉴权、幂等、删除申请）、`ping` / `healthz`、管理后台（登录、CSRF、限流、仪表盘、用户列表、
用户详情、清除）、迁移与 bootstrap、本地证书与 HTTPS。

## 安全说明

- 访问令牌只在 `enroll` 响应中返回一次，服务端只保存 `sha256(token)`；管理界面从不显示令牌或注册密钥。
- 服务端**不记录请求体**；同步失败时 `sync_logs.error` 只保存服务端生成的错误码。
- 来源 IP 只保存截断后的网段（IPv4 `/24`、IPv6 `/48`）。
- 管理后台：密码使用 `werkzeug.security` 哈希；所有 POST 表单带 CSRF 令牌；
  会话 Cookie 为 HttpOnly + SameSite=Lax，HTTPS 下自动加 Secure；登录失败限流（默认 5 次/分钟/IP）。
- 管理页面响应头：`Cache-Control: no-store`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`。
- 仅在确实位于可信反向代理之后时设置 `BYQ_OPS_TRUST_PROXY=1`，否则客户端可伪造 `X-Forwarded-For`。

## 通知采集和可选服务

从仓库内的 ops-backend 目录执行 docker compose up -d --build。构建需要相邻的 backend 目录。collector 独立运行，持久卷 notice_data 保存采集库和发布结果。app 以只读方式挂载该卷。用 docker compose logs -f collector 查看刷新情况，首轮发布后在管理后台查看高校覆盖情况。

在 .env 中按需设置 BYQ_OPS_AI_KEY 和 BYQ_SMTP_USER。模型加密密钥需长期保留。QQ 邮箱授权码单独保存在本机 instance/secrets/smtp_password，文件只写授权码，允许容器用户 UID 10001 读取。该目录只读挂载到 /run/secrets，请只放此服务所需的凭据。修改配置后重新执行 docker compose up -d --force-recreate app。

Windows 本机运行时使用项目已有的 keyring 读取 Windows 凭据。服务名称为 baoyan-quanliucheng，ops-smtp-user 保存发件邮箱，smtp:加完整邮箱地址对应 QQ 授权码。BYQ_SMTP_USER 优先于本机保存的发件邮箱。学生登录需要 HTTPS 服务地址，start-admin.cmd 提供的 HTTP 页面供本机管理使用。

## 自动测试与交付

GitHub Actions 在推送、合并请求或手动触发时编译前端，运行两套后端测试，构建镜像并检查采集结果能否被后台读取。主分支通过后可下载 server-images，解压后执行 docker load -i server-images.tar.gz，再在 ops-backend 目录执行 docker compose -p baoyan up -d --no-build。已有部署请沿用原 Compose 项目名及数据卷，可直接用上方源码构建命令更新。

# 运营后台 API 契约（v1）

桌面客户端「保研全流程管理」可选的云同步接口。客户端**只**上传下文明列出的脱敏文本字段；
服务端对白名单之外的任何字段一律拒绝（`400 unknown_fields`），并且**从不记录请求体**。

- 基础路径：`https://<主机>/api/v1`
- 请求体：UTF-8 编码的 JSON 对象（`Content-Type: application/json`）
- 响应体：`application/json; charset=utf-8`，中文不转义
- 请求体上限：512 KB（524288 字节），超出返回 `413`
- 时间格式：ISO 8601 带时区，例如 `2026-12-11T10:00:00+08:00`；服务端返回值统一为 UTC（`...+00:00`）
- 认证：`Authorization: Bearer <token>`（`enroll`、`ping` 除外）

---

## 1. `POST /api/v1/enroll` — 注册 / 轮换令牌

用共享注册密钥换取用户 ID 和访问令牌。令牌明文**仅在本次响应中返回**，服务端只保存 `sha256(token)`。

### 请求

```json
{
  "enroll_key": "共享注册密钥（服务端环境变量 BYQ_OPS_ENROLL_KEY）",
  "client_id": "0123456789abcdef0123456789abcdef",
  "app_version": "1.0.0"
}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `enroll_key` | string | 是 | ≤ 1024 字符；使用常量时间比较 |
| `client_id` | string | 是 | 32 位**小写**十六进制，由客户端随机生成并持久保存 |
| `app_version` | string | 是 | ≤ 200 字符 |

请求体中出现其他字段同样返回 `400 unknown_fields`。

### 成功响应 `200`

```json
{
  "user_id": "u_9f2c1a7b3d4e5f60",
  "token": "6f1c…（64 位小写十六进制）"
}
```

- 同一 `client_id` 再次调用：**保持 `user_id` 不变，轮换令牌**（返回新 token，旧 token 立即失效）。
- 每个 IP 每分钟最多 20 次（每个 worker 进程内计数），超出返回 `429 {"error": "rate_limited"}` 并带 `Retry-After` 头。

### 错误

| 状态码 | 响应 | 说明 |
|---|---|---|
| 401 | `{"error": "invalid_enroll_key"}` | 注册密钥错误 |
| 400 | `{"error": "invalid_value", "field": "client_id"}` | `client_id` 格式不符（字段名见下表） |
| 400 | `{"error": "unknown_fields", "fields": ["device_name"]}` | 出现白名单以外的字段 |
| 400 | `{"error": "invalid_json"}` | 请求体不是 JSON 对象 |
| 429 | `{"error": "rate_limited"}` | 频率限制 |
| 503 | `{"error": "server_not_configured"}` | 服务端未配置 `BYQ_OPS_ENROLL_KEY` |

`invalid_value` 的 `field` 取值：`enroll_key`、`client_id`、`app_version`。

---

## 2. `POST /api/v1/sync` — 上传脱敏数据

需要 `Authorization: Bearer <token>`。

### 请求

```json
{
  "client_id": "0123456789abcdef0123456789abcdef",
  "app_version": "1.0.0",
  "sent_at": "2026-12-11T10:00:00+08:00",
  "consents": {"profile": true, "ai_chat": false},
  "profile": {
    "major": "计算机科学与技术",
    "grade_band": "前10%",
    "english_band": "六级",
    "region_pref": ["上海", "江苏"]
  },
  "applications": [
    {
      "school": "浙江大学",
      "college": "计算机科学与技术学院",
      "program": "计算机科学与技术",
      "batch": "夏令营",
      "status": "准备中",
      "year": 2027
    }
  ],
  "ai_messages": [
    {
      "run_id": "r_20261211_0001",
      "question": "夏令营面试一般考什么？",
      "answer": "通常包括专业英语、专业课和综合面试。",
      "created_at": "2026-12-11T09:00:00+08:00",
      "redaction": "none"
    }
  ],
  "sync_state": {"last_success_at": "2026-12-11T09:30:00+08:00", "pending_count": 3, "last_error": null}
}
```

### 字段白名单

顶层对象**只能**包含以下 8 个键：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `client_id` | string | 是 | 32 位小写十六进制，且必须与令牌所属用户一致 |
| `app_version` | string | 是 | ≤ 200 字符 |
| `sent_at` | string | 否 | ISO 8601，≤ 200 字符 |
| `consents` | object | 是 | 见下 |
| `profile` | object \| null | 否 | 缺省视为 `null`；见下 |
| `applications` | array | 否 | ≤ 200 项；缺省视为 `[]`；见下 |
| `ai_messages` | array | 否 | ≤ 200 项；缺省视为 `[]`；见下 |
| `sync_state` | object \| null | 否 | 缺省 / `null` 表示本次不更新；见下 |

`consents`（授权）：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `profile` | boolean | 否 | 缺省为 `false`。覆盖「资料 + 申请」 |
| `ai_chat` | boolean | 否 | 缺省为 `false`。覆盖「AI 问答」 |

`profile`（资料；每个字段可为 `null`）：

| 字段 | 类型 | 约束 |
|---|---|---|
| `major` | string \| null | ≤ 200 字符 |
| `grade_band` | string \| null | 枚举：`前5%` `前10%` `前20%` `前50%` `其他` `未填写` |
| `english_band` | string \| null | ≤ 200 字符 |
| `region_pref` | array[string] \| null | ≤ 10 项，每项 ≤ 200 字符 |

`applications[]`（申请；6 个键全部必填）：

| 字段 | 类型 | 约束 |
|---|---|---|
| `school` | string | ≤ 200 字符 |
| `college` | string | ≤ 200 字符 |
| `program` | string | ≤ 200 字符 |
| `batch` | string | 枚举：`夏令营` `预推免` `正式填报` `复试` `其他` |
| `status` | string | 枚举：`准备中` `已提交` `已入营` `未入营` `复试中` `待录取` `已确认` `已放弃` |
| `year` | integer | 2020–2035（必须是 JSON 整数） |

`ai_messages[]`（问答）：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `run_id` | string | 是 | ≤ 200 字符 |
| `question` | string | 是 | ≤ 2000 字符 |
| `answer` | string | 是 | ≤ 2000 字符 |
| `created_at` | string \| null | 否 | ISO 8601，≤ 200 字符 |
| `redaction` | string | 是 | 枚举：`none` `quoted_material_removed` |

`sync_state`（客户端同步状态；字段均可省略）：

| 字段 | 类型 | 约束 |
|---|---|---|
| `last_success_at` | string \| null | ISO 8601，≤ 200 字符 |
| `pending_count` | integer | ≥ 0，缺省 0 |
| `last_error` | string \| null | ≤ 200 字符 |

除 `question` / `answer`（≤ 2000 字符）外，所有字符串均 ≤ 200 字符；`applications`、`ai_messages` 数组 ≤ 200 项。

### 授权门控

| 授权 | 服务端行为 |
|---|---|
| `consents.profile = true` | 保存 `profile`（`null` 则删除资料）；用**完整列表**替换 `applications` |
| `consents.profile = false` | 删除该用户已保存的资料和申请；`accepted` 中两项为 `false` / `0` |
| `consents.ai_chat = true` | 追加 `ai_messages`（幂等，见下） |
| `consents.ai_chat = false` | 不保存任何问答，并删除该用户此前共享的问答；`accepted.ai_messages = 0` |

无论授权与否，**所有字段都会先经过白名单与取值校验**（例如未授权时携带 `ai_messages[0].ocr_text` 仍返回 `400`）。
`sync_state` 与授权无关，只要提供就会保存。

### 写入语义

- **资料**：整体替换。
- **申请**：按完整列表替换；唯一键为 `school + college + program + batch + year`，列表中键重复时以最后一项为准。
- **问答**：只追加，唯一键为 `(user_id, run_id, sha256(question))`；重复上传同一条不会产生新记录。
- **同步状态**：整体替换。
- **同步日志**：每次通过认证的调用写一行 `sync_logs`（时间、各项数量、结果、错误码、截断到 /24 或 /48 的来源 IP 段）。

### 成功响应 `200`

```json
{
  "ok": true,
  "accepted": {"profile": true, "applications": 1, "ai_messages": 1},
  "server_time": "2026-12-11T02:00:00+00:00"
}
```

- `accepted.profile`：本次同步后该用户是否保存有资料。
- `accepted.applications`：本次保存的申请条数（去重后）。
- `accepted.ai_messages`：**本次新增**的问答条数；重复同步同一条问答时为 `0`。

用户已申请删除时，响应多一个 `note` 字段，且不保存任何业务数据：

```json
{
  "ok": true,
  "accepted": {"profile": false, "applications": 0, "ai_messages": 0},
  "server_time": "2026-12-11T02:00:00+00:00",
  "note": "delete_requested"
}
```

### 错误

| 状态码 | 响应 | 说明 |
|---|---|---|
| 401 | `{"error": "unauthorized"}` | 缺少 / 格式错误 / 已失效的 Bearer 令牌 |
| 400 | `{"error": "unknown_fields", "fields": ["profile.nickname", "applications[0].file_path"]}` | 出现白名单以外的字段。`fields` 列出字段路径（按「顶层 → consents → profile → applications → ai_messages → sync_state」顺序，最多 50 个）；**不会写入任何数据** |
| 400 | `{"error": "invalid_value", "field": "applications[0].status"}` | 类型、长度或取值不合法；`field` 为字段路径 |
| 400 | `{"error": "invalid_json"}` | 请求体不是 JSON 对象 |
| 413 | `{"error": "payload_too_large"}` | 请求体超过 512 KB |

`invalid_value` 的 `field` 路径示例：`client_id`、`app_version`、`sent_at`、`consents.profile`、`consents.ai_chat`、
`profile`、`profile.major`、`profile.grade_band`、`profile.english_band`、`profile.region_pref`、
`applications`、`applications[3].batch`、`applications[3].year`、`ai_messages`、`ai_messages[0].question`、
`ai_messages[0].redaction`、`ai_messages[0].created_at`、`sync_state.pending_count`、`sync_state.last_error`。

---

## 3. `POST /api/v1/delete-request` — 申请删除数据

需要 `Authorization: Bearer <token>`。无需请求体（请求体不会被解析或保存）。

- 将用户标记为 `delete_requested` 并记录时间；**停止保存其新的业务数据**（后续 `/sync` 返回上面的 `note: delete_requested`）。
- 已保存的数据保留，直到运营人员在管理后台执行「清除」。
- 幂等：重复调用返回相同结果，保留首次申请时间。

### 成功响应 `200`

```json
{"ok": true, "status": "delete_requested"}
```

### 错误

| 状态码 | 响应 |
|---|---|
| 401 | `{"error": "unauthorized"}` |

---

## 4. `GET /api/v1/ping` — 连通性探测

无需认证。

```json
{"ok": true, "server_time": "2026-12-11T02:00:00+00:00", "api_version": "1"}
```

---

## 5. 其他端点

- `GET /healthz` → `200 {"ok": true}`（数据库不可用时 `503 {"ok": false}`）
- `/api/v1/*` 下未定义的路径 → `404 {"error": "not_found"}`；方法不允许 → `405 {"error": "method_not_allowed"}`
- 服务端内部错误 → `500 {"error": "internal_error"}`（响应中不含任何请求内容）

---

## 6. 客户端实现建议

1. 令牌与 `client_id` 持久保存在本地；收到 `401 unauthorized` 时用 `enroll` 重新注册（会轮换令牌）。
2. 后端不可用（超时、DNS、TLS 失败、5xx）时**不影响本地功能**，下次再同步即可。
3. 收到 `400` 时不要重试同一份数据：按 `error` / `field` / `fields` 修正后重试。
4. 不要上传文件、OCR 文本、本地路径、邮箱凭据或任何白名单以外的字段——服务端会直接拒绝整次同步。
5. 只有在用户明确授权时才上传对应类别的数据，并在每次同步的 `consents` 中如实上报。
6. 本地联调时信任 `ops-backend/instance/local-ca.pem`（见 README「本地运行」）。


## 学生邮箱登录

- POST /api/v1/email/send 提交 JSON 字段 email。成功时返回 ok 为 true。每个邮箱重发间隔 60 秒，每小时最多 5 次，同一 IP 每小时最多 30 次。
- POST /api/v1/email/login 提交 email、字符串格式的 6 位 code 和 32 位小写十六进制 client_id。原接入设备首次绑定需带原 Bearer 令牌。成功返回 user_id 和 token，旧令牌失效。
- 验证码 5 分钟过期，错误 5 次后失效。401 表示验证码错误或已失效，409 表示已有设备绑定冲突，429 表示限流，503 表示邮件服务不可用。

邮箱索引用 BYQ_OPS_SECRET_KEY 计算带密钥的摘要，部署时请稳定保存这个密钥。更换它会影响现有邮箱与账号的关联。

公开公告分页见[通知同步](../docs/通知同步.md)，模型查询和推理见[模型管理](../docs/AI服务.md)。

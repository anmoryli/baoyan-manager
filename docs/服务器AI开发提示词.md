# 交给服务器开发 AI 的任务书

你是本项目的服务端负责人。请直接阅读现有工程、实现功能、运行测试并交付可部署代码。项目名为“保研全流程管理”。服务器负责 Web 管理、用户业务数据同步、模型配置和推理代理。学生使用 Windows 单文件 EXE。服务器和桌面端按本文接口分别开发，优先交付可供桌面端调用的服务。

## 1. 工作范围和现状

先列 TODO，核对现有路由、数据库和部署方式。已有 ops-backend 时复用 Flask、SQLite、Jinja2、管理员登录、CSRF、数据库迁移、Docker Compose 和 Caddy。先读 ops-backend/API.md、app/admin、app/api、app/migrations、run_local.py。桌面代码位于 backend/byq/services/{llm,agent,sync}.py、backend/byq/api/ai_api.py 和 frontend/src/pages。服务器只有任务书时，按下面的契约独立实现，提供可下载的 OpenAPI 3.1 文件和模拟客户端。缺失的旧接口字段向项目方索取 API.md，注明兼容性待核对。

不改产品版本号。使用中文写注释、页面和说明。保留现有数据，迁移前备份并验证恢复。开发、测试用虚构数据。生产部署、覆盖原服务或改生产库前先给出变更清单和回滚方法。禁止把私钥、生产数据、模型密钥或管理员凭据写入仓库、镜像、网页源码和示例。

## 2. 管理员网页

沿用 /admin/login 和管理员会话。整洁、紧凑，暖白底、深绿主色。优先展示数据、最近状态和可执行操作。手机可查看，宽表格独立滚动。所有长列表支持搜索、筛选、稳定排序、每页 20/50/100 条、上一页、下一页和跳页。筛选后回首页，返回列表保留筛选和页码。空数据、加载失败、过期状态分别展示。

    保研管理   概览   用户   模型配置   同步日志   审计记录       退出
    用户总数     近24小时活跃     同步失败     模型健康     当前配置修订号
    搜索用户 ID / 昵称 / 本科院校       最近在线 ▼    同步状态 ▼
    用户             专业       申请数    最近活跃    同步状态    详情
    ──────────────────────────────────────────────────────────
    林同学 · u_demo   计算机        6      2 分钟前      成功      查看
    共 128 条                           上一页  1 / 7  下一页

页面与权限：

- /admin/ 展示真实统计、近七天活跃趋势、同步失败原因和模型最近一次真实检测时间。活跃指过去 24 小时有已认证请求，单独展示最后同步时间。
- /admin/users 与 /admin/users/<user_id> 展示每人的资料、申请进度、日程任务、材料目录、已授权的脱敏问答、工具活动摘要、设备版本和同步记录。详情分标签页，默认仅显示概要，点击才加载各分页。字段缺失显示“未填写”。设备 ID 和用户 ID 分开展示，旧版按安装实例识别，跨设备合并必须验证账号归属。
- /admin/models 展示当前生效配置、备用配置、连通性、流式能力、最近错误、延迟、用量及历史修订。支持新增、编辑、换密钥、真实测试、发布、停用、回滚。新配置先存草稿，测试通过再原子发布。管理员并发编辑使用修订号冲突检查。回滚生成更高修订号。保存后仅显示密钥末四位，密钥输入留空表示沿用，换供应商必须重新填密钥。
- /admin/sync-logs、/admin/audit 展示请求 ID、时间、结果、操作者、用户 ID、记录数及脱敏错误。记录查看敏感详情、修改配置、停用用户和删除操作。管理员页面写操作启用 CSRF，登录限流，Cookie 启用 HttpOnly、Secure、SameSite，支持退出和会话过期。所有管理路由仅管理员可用。
- 使用现有服务端渲染表单即可。新增 POST /admin/models、POST /admin/models/<id>/test、POST /admin/models/<id>/publish、POST /admin/models/<id>/rotate-key、POST /admin/models/<id>/rollback。表单传 csrf_token 和 expected_revision。成功后跳转到详情，冲突返回 409，校验错误返回 422。发布及回滚再次检查目标配置可用性。

## 3. 模型统一由服务器管理

初始供应商 SiliconFlow，模型 tencent/Hunyuan-MT-7B，完整上游地址 https://api.siliconflow.cn/v1/chat/completions。SDK 使用 base_url 时只填到 /v1，避免重复追加路径。密钥由管理员在服务器录入。已分发旧 EXE 内含旧密钥，上线前准备新密钥并制定旧版过渡及撤销计划。新 EXE 只带服务器地址和客户端身份，不带供应商密钥。

服务器加密存储供应商密钥，主密钥通过部署环境的密钥管理提供，与数据库分离。只允许配置的 HTTPS 上游域名，禁止转发到内网、环回、云元数据地址及未批准的重定向。客户端无权指定上游 URL、密钥或任意模型。上游请求使用服务器自己的 Authorization。屏蔽日志中的请求正文、令牌和上游敏感报错。

发布后所有 worker 从共享持久化存储获取当前修订。每次新推理按当前生效配置处理。进行中的会话固定本次修订，下一次提问使用新修订。管理员轮换密钥后客户端无需重启。上游 401/403 标记密钥异常并提醒管理员，429 展示限流与重试时间。仅在管理员预先启用备用模型、数据处理范围一致且未输出首段时允许切换一次。流已开始则报告中断，禁止重复生成或重复计费。无有效凭据时给学生显示“AI 服务暂不可用，请稍后重试”。换密钥需要管理员提供可用的新凭据。

## 4. 桌面端调用契约

正式环境基址 https://<实际域名>，路径均相对基址。JSON 使用 UTF-8，时间采用带时区 ISO 8601，网页按北京时间显示。除注册、探活外，客户端请求头 Authorization: Bearer <device_token>。服务端从令牌识别用户。客户端令牌只允许访问本人数据及推理代理。每个响应带 X-Request-ID。现有 v1 保持原响应结构，新增接口错误示例：

    {"error":"model_unavailable","message":"AI 服务暂不可用","request_id":"req_demo","retryable":true}

400 参数错误，401 客户端身份失效，403 无权访问，409 修订冲突或请求重复，413 超限，422 字段不合法，429 限流并返回 Retry-After，502 上游异常，503 暂无可用配置，504 超时。供应商拒绝密钥时给客户端返回 503，避免误触发设备重新注册。

### 4.1 注册和现有数据同步

保留 GET /api/v1/ping、GET /healthz、POST /api/v1/enroll、POST /api/v1/sync、POST /api/v1/delete-request。v1 细节以 ops-backend/API.md 为准。注册示例：

    POST /api/v1/enroll
    {"enroll_key":"<注册凭据>","client_id":"0123456789abcdef0123456789abcdef","app_version":"1.0.0"}
    200 {"user_id":"u_demo","token":"<64位小写十六进制令牌>"}

保持原版相同 client_id 再注册时轮换令牌的行为。新分发使用一次性激活码绑定设备，禁止把永久共享管理凭据打包。新增 POST /api/v2/activate，请求 {"code":"<一次性激活码>","client_id":"<32位小写十六进制>","app_version":"1.0.0"}，成功响应同 enroll。后台生成短期一次性码，原子核销，限制尝试次数。令牌服务端只存摘要，客户端用系统凭据库。管理员可以吊销单台设备。注册凭据与模型密钥分开。

### 4.2 获取实时配置

    GET /api/v1/ai/config
    If-None-Match: "ai-41"
    200 OK
    ETag: "ai-42"
    Cache-Control: private, no-cache
    {"revision":42,"enabled":true,"model":"tencent/Hunyuan-MT-7B","display_name":"混元","mode":"json_local","stream":true,"chat_path":"/api/v1/ai/chat/completions","max_output_tokens":1024,"updated_at":"2026-12-15T10:00:00+08:00"}

未变化返回 304 空正文。未配置返回 200、enabled=false 和明确状态。客户端启动、恢复联网、打开 AI 页及每次新提问前条件获取。页面打开期间每 30 秒检查一次。响应仅含公开能力和相对路径。密钥更新也递增 revision。客户端在本地 SQLite 缓存公开配置，离线显示最近更新时间。服务端接到旧修订号请求时在调用供应商前返回 409 config_changed 和 current_revision，客户端刷新配置后用原请求 ID 重试一次。

### 4.3 推理与流式响应

    POST /api/v1/ai/chat/completions
    Content-Type: application/json
    X-Config-Revision: 42
    Idempotency-Key: <每次推理唯一的 UUID>
    {"model":"tencent/Hunyuan-MT-7B","messages":[{"role":"user","content":"如何准备夏令营？"}],"stream":true,"temperature":0.2,"max_tokens":512}

兼容 OpenAI Chat Completions。model 允许省略或等于当前生效模型。按用户和幂等键去重，工具参数提取与最终回答使用不同键。鉴权、请求体大小、并发和用量限制在转发前完成。禁止向客户端透传供应商响应头里的敏感字段。客户端断开时取消上游请求。非流式示例：

    {"id":"chat_demo","object":"chat.completion","created":1797292800,"model":"tencent/Hunyuan-MT-7B","choices":[{"index":0,"message":{"role":"assistant","content":"先整理成绩单。"},"finish_reason":"stop"}]}

流式使用 text/event-stream，关闭反向代理缓冲，每帧后两个换行，立即 flush。示例：

    data: {"id":"chat_demo","object":"chat.completion.chunk","created":1797292800,"model":"tencent/Hunyuan-MT-7B","choices":[{"index":0,"delta":{"content":"先整理成绩单。"},"finish_reason":null}]}

    data: {"id":"chat_demo","object":"chat.completion.chunk","created":1797292800,"model":"tencent/Hunyuan-MT-7B","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}

    data: [DONE]

流中失败发送 data: {"error":{"code":"upstream_interrupted","message":"回答中断","request_id":"req_demo"}} 并关闭，桌面端保留部分回答并标记失败。供应商支持原生工具时 mode=native，透传标准 tools、tool_choice、tool_calls 和 tool 消息。混元使用 json_local，普通消息提取 JSON，禁止向该模型发送 tools。工具在桌面本地按白名单和参数校验执行，服务器只做推理。模型输出的文件路径、任意 URL 和命令均不得直接执行。

### 4.4 自动同步全量业务记录和增量变更

学生端完成服务开通后自动同步约定的业务记录，去掉管理员配置、手动上传和反复选择开关。首次开通清楚说明同步范围、用途、接收方、保存期限和删除途径。保留现有授权记录，旧用户拒绝过的类别继续按已有选择处理。对超出必要范围的问答正文、个人材料等按单独明确授权处理。AI 推理所需的临时上下文与后台长期保存分开。管理员只查看有权限保存的数据。

    POST /api/v2/sync
    Idempotency-Key: 93ae20df-d736-494a-9532-7dd425256643
    {"schema_version":2,"batch_id":"93ae20df-d736-494a-9532-7dd425256643","mode":"delta","sent_at":"2026-12-15T10:00:00+08:00","records":[{"kind":"application","record_id":"app_12","revision":3,"op":"upsert","updated_at":"2026-12-15T09:59:00+08:00","data":{"school":"示例大学","college":"计算机学院","program":"软件工程","batch":"预推免","year":2027,"status":"准备中"}}]}
    200 {"batch_id":"93ae20df-d736-494a-9532-7dd425256643","accepted":1,"duplicates":0,"rejected":[],"server_time":"2026-12-15T10:00:01+08:00"}

mode 为 snapshot 或 delta。首次快照分批，后续变更入持久化队列，联网自动补传。每批最多 100 条、1 MiB。只按显式 op=delete 删除，此时 data 为空对象。保存删除修订，防止旧快照恢复已删数据。用户身份来自令牌。以用户、设备、kind、record_id 唯一定位，revision 单调递增。同一批同一内容重传返回原结果，换内容返回 409。逐条拒绝项包含 index、record_id、code、retryable。客户端只确认已接收或已去重的记录，永久拒绝显示原因，暂时失败指数退避。GET /api/v2/sync/status 返回 {"last_success_at":null,"last_batch_id":null,"accepted_total":0}。

严格定义 data 白名单并生成 JSON Schema。以下为允许的字段，未采集的可缺省。

- profile：display_name、undergrad_school、major、grade_band、english_band、region_pref。
- application：school、college、program、batch、year、status、deadline。
- task、event：title、kind、status、due_at、application_id。
- material：category、version_count、updated_at、application_id，仅目录统计。
- ai_message：run_id、question、answer、created_at、redaction，仅已授权、脱敏且未引用私人材料的问答。
- tool_event：run_id、seq、tool_call_id、name、status、elapsed_ms、error_code。仅活动摘要。
- favorite：notice_id、school、title、official_url。

禁止同步原始文件、OCR 全文、本地路径、身份证号、登录凭据、密钥、完整工具参数或未经授权的聊天正文。保留数据查看和删除申请入口。已有 v1 授权门控继续生效，v2 在服务端核验授权范围，禁止依赖客户端伪造同意。补齐服务开通、授权记录、撤回和删除处理的接口文档及测试。

## 5. 桌面端联调要求

服务器有桌面源码时同步完成以下改造。仅有服务端时，将这些要求写入 docs/桌面端联调.md，逐项标明服务端已实现接口与桌面待接入点。

- 侧栏的“帮助与数据”改为“帮助”。保留使用手册、个人数据说明与删除申请、版本信息、关闭方式、学生自己的邮件提醒。移除服务器地址、注册密钥、模型密钥、模型选择、运维诊断和管理员同步日志。清理路由、快捷入口和“去设置”跳转。学生仍能看到同步状态与失败提示。
- 修改 llm.py 与 agent.py，通过本机 Flask 进程向服务器取配置和推理，React 页面不接触设备令牌。清理旧打包脚本中的 AI_CONFIG、私有配置覆盖和旧资源残留。解包检查 EXE 内无供应商密钥。成品固定 dist/保研全流程管理.exe。
- 工具进度直接显示在每轮回答上方，执行时默认展开，结束后保留可点击摘要。检查 AiAdvisor.tsx 中 toolNode、open、ToolPanel、滚动容器及事件订阅。历史和实时复用同一套渲染，右侧详情面板由用户主动打开，输入框固定底部。没有发生工具调用时仅显示真实阶段。
- 保留本机 POST /api/ai/runs、GET /api/ai/runs/<run_id>、GET /api/ai/runs/<run_id>/stream?after=0、POST /api/ai/runs/<run_id>/cancel 和 retry。远程模型的 token 流与本机工具事件流分开处理。工具参数提取阶段也显示进度，JSON 不进入回答正文。

    正在处理 · 已完成 2 项
    ✓ 读取档案                0.2 秒
    ✓ 查询通知                找到 6 条
    … 核对官网                查看详情
    ─────────────────────────────────
    输入问题…               [停止生成]

本机 SSE 每帧带 id、event 和 data，示例：

    id: 8
    event: tool_progress
    data: {"run_id":"r_demo","seq":8,"tool_call_id":"t1","name":"search_local_notices","message":"正在查找本地通知","percent":50}

处理 run_start、phase、tool_start、tool_progress、tool_done、tool_error、tool_cancelled、token、answer_reset、recommendations、error、run_done。用 run_id + tool_call_id 更新步骤，用 run_id + seq 去重。重连按 after 和 Last-Event-ID 中较大的有效序号恢复。刷新时先回放历史，再订阅增量。取消、切换对话和错误时清理旧订阅。展示耗时、结果条数、脱敏错误和可点击官网来源，保留用户向上翻阅的位置。

## 6. 交付与验收

1. 提供 Docker Compose 一键启动、HTTPS、数据卷、迁移、备份恢复、健康检查、关闭代理缓冲和密钥轮换说明。管理入口与客户端 API 权限隔离，公网只暴露必要 HTTPS 入口。
2. 用两个虚构用户验证隔离、禁止越权、同步断网恢复、重复请求、旧修订、删除后重试、敏感字段拒绝。旧 v1 客户端继续使用原接口。实际登录检查桌面和手机宽度、用户详情、搜索、分页、空状态。
3. 验证模型 A 切换到 B、换密钥、密钥过期、停用和回滚。证明不重启 EXE 即可生效，旧流能完成，新请求采用新配置。用混元验证普通问答、通知 JSON 参数提取、工具步骤实时显示、取消、刷新续接和历史回放。实际供应商测试只用虚构信息。分别列出真实测试、模拟测试和阻塞项。
4. 在 docs 下交付 OpenAPI、curl 示例、桌面联调说明、错误码表、部署和回滚手册。最终回复提供实际 HTTPS 基址、登录地址、配置修订号、接口文档位置、测试结果、Git 提交号。密钥与密码通过私密渠道交付。缺少域名或部署权限时先交付本地可运行服务和联调结果，明确列出所缺信息。

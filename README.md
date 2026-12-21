# 保研全流程管理

大学四年可从「成长计划」开始，按学期积累课程、竞赛、科研、实践和其他经历，核对推免条件后准备多校申请。

- [成长与推免管理](docs/成长与推免管理.md)
- [项目、科研、实践和简历](docs/项目与经历.md)
- [智能体、全局记忆、模型与 MCP 工具](docs/智能体工作台.md)

面向第一次接触保研的本科生的 Windows 桌面应用：建档 → 发现通知 → 多校申请 → 材料复用 → 日程提醒 → AI 定位 → 确认录取 → 归档。

- 学生端交付物：`dist/保研全流程管理.exe`（单文件，双击即用，无需安装 Python、Node.js、Office）
- 运营后台：`ops-backend/`（独立项目，独立数据库与管理员登录，Docker 部署）
- 本目录是开发工程（产品设计、源码、测试与打包脚本）。学生端不分发源码。

## 学生端

双击 `dist/保研全流程管理.exe`。各版本共用学生数据，请先退出正在运行的版本。

- 首页按本机日期汇总今天到期和已逾期的未完成任务。点任务可以展开对应阶段，已跳过的阶段不计入进度。
- 多校申请的“全部申请”支持按学校、学院、方向、批次或状态搜索。点“切换看板”按状态查看，点卡片进入详情。
- 档案标题显示已填字段数量。AI 输入框固定在对话区底部，按 Enter 发送，Shift + Enter 换行。
- 上翻阅读时点“回到最新”可继续跟随回答。重新打开生成中的对话会接着显示新内容。

## 设备验证与发布

桌面端已内置[服务器设备验签公钥](backend/byq/data/device-server.pem)，RSA 3072 位，原始 PEM 文件的 SHA-256 为 `f5404de35f4980f00bd899d4f1573f5d9293cc4c65829d861d8078acaf320774`。服务端更换密钥后，先比对新公钥指纹，再替换该文件、更新本文指纹并重新打包。接口约定见[设备绑定说明](docs/服务端设备绑定开发提示词.md)。仅联调时可由管理员安装到 C:\ProgramData\BaoyanManager\device-server.pem。缺少公钥或服务端设备接口时，新版仅允许进入登录和设备管理界面。

## 邮箱登录和服务器功能

启动后按提示激活或用邮箱登录，联网验证设备后进入工作区。每个账号最多两台设备，每台设备同时归属一个账号。在「数据与隐私 → 已绑定设备」自助解绑。默认公网地址为 `http://175.24.205.213`，使用 80 端口。HTTP 明文传输激活码、令牌、对话和同步数据，部署 HTTPS 后需更新发行包的服务地址。学生只需运行 EXE。详见[桌面端激活和模型选择](docs/桌面端激活.md)。

- [服务器部署与凭据配置](ops-backend/README.md)说明如何一起启动后台、采集服务和 HTTPS 入口。
- [通知采集](docs/通知采集.md)和[通知同步](docs/通知同步.md)说明如何从研招网和学校官网采集、查看覆盖报告，以及如何设置 BYQ_NOTICE_SERVER。
- [模型管理](docs/AI服务.md)说明如何为运营后台配置模型、测试、发布和回滚。学生端自动使用设备激活时绑定的地址。

## 技术结构

| 部分 | 位置 | 说明 |
|---|---|---|
| 后端 | `backend/byq` | Python Flask + SQLite；PDF 合成用 PyMuPDF，OCR 用 RapidOCR（onnxruntime），邮件用 smtplib，凭据用系统凭据存储 |
| 前端 | `frontend` | React + TypeScript + Vite；pdf.js 预览真实 PDF；构建产物在 `resources/static` |
| 桌面外壳 | `electron` | Electron：启动后端、单实例、托盘、关闭行为、DOCX→PDF（docx-preview + printToPDF）、文件对话框 |
| 资源 | `resources` | 前端静态文件、中文字体（Noto Sans SC，OFL）、图文手册、后端运行时 |
| AI | `backend/byq/services/agent.py` | 混元通过普通消息生成回答，本机负责查通知和比对条件。其他支持原生工具调用的模型使用 Deep Agents |
| 运营后台 | `ops-backend` | Flask + SQLite，管理员浏览器登录，鉴权 HTTPS 接口 |

## 混元和本机管理页

- AI 页面每 30 秒刷新模型信息。每次提问和重试都会单独向已绑定的服务器确认配置，整轮请求使用同一修订。配置获取失败时改用本机配置。Windows 本机调试可使用系统凭据 baoyan-quanliucheng / local-model 和用户数据目录中的 local-model.enabled 标记，调用硅基流动混元模型。
- 工具进度只在右侧展示，手动收起后可点“工具活动”重新打开。通知检索先筛选再分页。通过设备验证后，EXE 持续轮查研招网招生单位，推免专栏与学校官网默认每轮完成后等 5 分钟再查，重启后续抓。详见[通知采集说明](docs/通知采集.md)。
- 发起 AI 问答时，问题和相关档案会发给模型服务。询问自己的个人陈述等材料时，匹配材料的文字也会随问题发送。运营后台的同步授权单独管理。
- 查询招生通知时，模型提取筛选词，客户端只接受问题里出现的地区、批次、学校关键词和专业。结果中的标题和截止日期来自本地通知库。
- 管理员在项目目录双击 `ops-backend/start-admin.cmd`，浏览器打开 [本机管理页](http://127.0.0.1:8766/admin/login)。本机地址仅供本机访问，异地客户端同步需要单独部署可访问的 HTTPS 服务。

## 开发运行（macOS / Linux）

```bash
cd backend && .venv/bin/python -m byq --port 8765 --no-services     # 后端
cd frontend && npx vite                                             # 前端（代理到 8765）
cd electron && npx electron .                                       # 桌面外壳（开发模式）
```

端到端检查与手册截图（驱动真实的 Electron 窗口）：

```bash
node build/automation/smoke.js            # 各页面冒烟
node build/automation/e2e.js              # 通知→申请→材料→预览→导出→首页
node build/automation/manual_capture.js /tmp/byq-manual <含真实通知的 data.db>
backend/.venv/bin/python build/manual/make_manual.py
```

## 测试

```bash
cd backend && .venv/bin/python -m pytest tests -q      # 后端 62 项（含两校两院两方向、页码 5→3、流式/取消/重连、同步脱敏）
cd ops-backend && .venv/bin/python -m pytest -q        # 运营后台 151 项
BYQ_DATA_DIR=/tmp/x backend/.venv/bin/python -m byq --selftest   # 打包后的自检
```

## Windows 打包

```bash
./build/package_win.sh all      # 前端 → 后端 → Electron → NSIS 单文件 EXE
```

- 后端：`build/make_win_backend.sh` 用 uv 交叉安装 Windows wheel，组装成自带 Windows Python 3.11 运行时的目录。
  原计划用 PyInstaller 在 Wine 里打包，但该环境的 Wine 在模拟线程时崩溃（onnxruntime / pip），因此改为自带运行时；
  对目标用户而言效果相同：不需要安装 Python。
- Electron：`electron-builder --win dir --x64`（在 macOS 上完成）。
- 单文件：`build/nsis/installer.nsi`，首次运行解包到 `%LOCALAPPDATA%\保研全流程管理\app-<版本>` 并显示进度，之后直接启动。

## 已知限制

见应用内「关于与帮助」。验证范围与未验证项见交付说明。


### 在 Windows 上构建学生端

已有 `build/win/win-unpacked` 桌面程序和 Windows 版 NSIS 时，在项目根目录执行以下 PowerShell 命令。构建使用独立目录，首次执行时在该目录安装锁文件指定的依赖。

```powershell
$ui = "$PWD\build\win\resources\static"
New-Item -ItemType Directory build/win/ui -Force | Out-Null
Copy-Item frontend/src,frontend/public,frontend/tsconfig.json,frontend/index.html,frontend/vite.config.ts,frontend/package*.json build/win/ui -Recurse -Force
Push-Location build/win/ui
try {
  if (!(Test-Path node_modules)) {
    npm.cmd ci
    if ($LASTEXITCODE) { throw '安装依赖失败' }
  }
  npm.cmd run build
  if ($LASTEXITCODE) { throw '前端构建失败' }
} finally { Pop-Location }
.\build\package-desktop.ps1
```

在 Windows 上检查 AI 对话页时，先确认 `build/win/resources` 下有构建好的 static、fonts 和 manual 目录，电脑已安装 Edge，且 build/automation 已按锁文件安装依赖。运行 `node build/automation/advisor-win.js`，脚本会创建独立的演示档案，用本机模拟模型检查长回答、刷新续接、换行和窗口缩放。

打包脚本排除 ai_api.json。分发时只取 dist/保研全流程管理.exe。首次解包通常位于本地应用数据目录，系统盘剩余不足 1250 MB 时改用 EXE 旁的 .baoyan- 开头的目录，需要写入权限。学生数据仍在用户目录。

校验通过后替换同名 EXE，上一份备份到 build/win/private。旧包包含旧凭据，请妥善保管。其他桌面外壳变更时先走完整打包流程。

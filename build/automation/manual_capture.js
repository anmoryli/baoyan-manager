// 生成使用手册的截图：驱动最终版本的界面走完“林知夏”的完整案例，逐步截图并记录需要标注的位置。
// 用法：node manual_capture.js [数据目录] [含真实通知的基础数据库]
const { _electron: electron } = require('playwright-core')
const path = require('path')
const fs = require('fs')
const os = require('os')
const { execFileSync, spawn } = require('child_process')

const ROOT = path.resolve(__dirname, '../..')
const ELECTRON = path.join(ROOT, 'electron/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron')
const dataDir = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'byq-manual-'))
const baseDb = process.argv[3] || ''
const outDir = path.join(ROOT, 'build/manual')
const shotDir = path.join(outDir, 'raw')
fs.mkdirSync(shotDir, { recursive: true })

const SECTIONS = [
  { key: 'start', title: '一、开始使用', intro: '第一次打开程序时，先花两分钟建立个人档案。档案里的专业、排名和英语成绩会在后面预填申请字段、比对招生条件时用到。' },
  { key: 'home', title: '二、首页与任务清单', intro: '首页只回答一个问题：现在最该做什么。任务清单按保研的七个阶段组织，可以勾选、修改、跳过。' },
  { key: 'notices', title: '三、发现保研通知', intro: '通知来自各高校研究生院与学院官网。招生条件、材料要求和截止时间都以官方原文为准；聚合站只用来发现新通知。' },
  { key: 'apply', title: '四、创建申请', intro: '看到合适的通知，可以直接从通知创建申请：学校、学院、方向和材料清单会自动填好。' },
  { key: 'materials', title: '五、材料库与多校复用', intro: '同一份成绩单可以用于所有申请；写给某所学校的个人陈述是专用材料，只在这所学校的申请里出现。' },
  { key: 'layout', title: '六、排版预览与导出', intro: '预览里看到的就是导出时的样子。拖动左侧清单，目录和页码会同步变化。' },
  { key: 'schedule', title: '七、日程与邮件提醒', intro: '报名截止等节点来自通知，也可以自己添加。提醒通过邮件发送，窗口关闭后可以在托盘继续运行。' },
  { key: 'ai', title: '八、AI 定位', intro: 'AI 定位会先读你的档案，再检索本机通知、核对高校原文、逐条比对条件。官网明文条件和 AI 的判断分开标注。' },
  { key: 'finish', title: '九、确认去向与归档', intro: '确认待录取后，把申请标记为“已确认”，其余申请归档，并做一次本地备份。' },
  { key: 'data', title: '十、数据与隐私、关于', intro: '数据默认只保存在本机。是否同步、同步哪些字段，由你自己决定。' },
]

const DEMO_TITLE = '示例大学计算机科学与技术学院 2027 年接收推免生通知'

async function main() {
  fs.mkdirSync(dataDir, { recursive: true })
  if (baseDb && fs.existsSync(baseDb)) fs.copyFileSync(baseDb, path.join(dataDir, 'data.db'))
  const seedOut = execFileSync(path.join(ROOT, 'backend/.venv/bin/python'), [path.join(__dirname, 'seed.py'), dataDir, '--no-profile'], { encoding: 'utf8' })
  const seed = JSON.parse(seedOut.trim().split('\n').pop())
  const S = seed.samples

  // 本地演示模型接口（仅用于生成 AI 界面截图）
  const support = spawn(path.join(ROOT, 'backend/.venv/bin/python'), [path.join(__dirname, 'manual_support.py')], { stdio: ['ignore', 'pipe', 'inherit'] })
  const llm = await new Promise((resolve, reject) => {
    support.stdout.once('data', (d) => resolve(JSON.parse(d.toString().trim())))
    setTimeout(() => reject(new Error('演示模型接口未启动')), 15000)
  })

  const app = await electron.launch({
    executablePath: ELECTRON,
    args: [path.join(ROOT, 'electron'), '--data-dir', dataDir],
    cwd: ROOT,
    env: { ...process.env, BYQ_HIDE: process.env.BYQ_SHOW ? '0' : '1' },
  })
  const page = await app.firstWindow()
  const problems = []
  page.on('pageerror', (e) => problems.push(`[pageerror] ${e.message}`))
  await page.waitForSelector('.sidebar', { timeout: 60000 })
  await page.setViewportSize({ width: 1560, height: 900 })

  const settle = (ms = 600) => page.waitForTimeout(ms)
  const nav = async (label) => {
    await page.locator('.sidebar .nav-item', { hasText: label }).first().click()
    await settle(500)
  }
  const steps = []
  const inView = (b) => b && b.x >= 0 && b.y >= 0 && b.x + b.width <= 1560 && b.y + b.height <= 900
  const shot = async (id, sec, title, body, see, targets = []) => {
    const file = `${id}.png`
    // 有标注目标在视口外时，先把它滚进来
    for (const t of targets) {
      try {
        const loc = page.locator(t).first()
        if (!(inView(await loc.boundingBox()))) {
          await loc.scrollIntoViewIfNeeded({ timeout: 2000 })
          await settle(300)
        }
      } catch (_) {}
    }
    await settle(450)
    // 等右下角的提示消失，避免遮挡截图
    try {
      await page.waitForFunction(() => document.querySelectorAll('.toast').length === 0, null, { timeout: 5000 })
    } catch (_) {}
    await page.screenshot({ path: path.join(shotDir, file), scale: 'css' })
    const boxes = []
    for (let i = 0; i < targets.length; i++) {
      try {
        const loc = page.locator(targets[i]).first()
        await loc.waitFor({ state: 'visible', timeout: 2500 })
        const b = await loc.boundingBox()
        if (b) boxes.push({ n: i + 1, x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height) })
        else problems.push(`[target] ${id} #${i + 1} 没有尺寸：${targets[i]}`)
      } catch (e) {
        problems.push(`[target] ${id} #${i + 1} 找不到：${targets[i]}`)
      }
    }
    steps.push({ id, sec, title, body, see, shot: file, targets: boxes })
    console.log('shot', id, boxes.length, 'targets')
  }

  try {
    // ---------------- 一、开始使用
    await page.getByPlaceholder('用于封面、导出文件命名和提醒邮件').fill('林知夏')
    await page.getByPlaceholder('如：示例大学').fill('示例大学')
    await page.getByPlaceholder('如：计算机科学与技术').fill('计算机科学与技术')
    await page.getByPlaceholder('2023 级').fill('2023 级')
    await page.getByPlaceholder('2027 届').fill('2027 届')
    await page.getByRole('button', { name: '已确定具备' }).click()
    await shot('01', 'start', '填写基本信息', '<p>双击「保研全流程管理.exe」后，程序会显示引导页。先填姓名、本科院校、本科专业和年级，并选择是否具备推免资格。</p>', '「下一步」按钮上方的步骤条走到“成绩与意向”。', [
      '.field:has(input[placeholder*="封面"])', '.field:has(input[placeholder="如：示例大学"])', '.field:has(input[placeholder="如：计算机科学与技术"])', '.btn.primary:has-text("下一步")',
    ])
    await page.getByRole('button', { name: /下一步/ }).click()
    await page.locator('input[placeholder="5"]').fill('5')
    await page.locator('input[placeholder="120"]').fill('120')
    await page.locator('input[placeholder="3.8"]').fill('3.86')
    await page.locator('input[placeholder="610"]').fill('610')
    await page.locator('input[placeholder="560"]').fill('560')
    await page.getByPlaceholder('如：人工智能、系统方向').fill('数据库、分布式系统')
    await page.getByRole('button', { name: '上海', exact: true }).click()
    await page.getByRole('button', { name: '浙江', exact: true }).click()
    await shot('02', 'start', '填写成绩与意向', '<p>接着填写成绩排名（名次 / 分母）、英语四六级、兴趣方向和地域偏好。排名和英语成绩会用来比对通知里的硬性条件；没填的项在 AI 定位里会显示为“缺少证据”。</p>', '所选地区变成陶土色。点「下一步」后看到七个阶段的任务清单。', [
      '.field:has(input[placeholder="5"])', '.field:has(input[placeholder="560"])', '.field:has(.row.wrap)', '.btn.primary:has-text("下一步")',
    ])
    await page.getByRole('button', { name: /下一步/ }).click()
    await shot('03', 'start', '确认任务清单', '<p>最后一步列出保研的七个阶段：本校推免资格准备、夏令营、预推免、正式填报、复试、待录取确认、归档。点「完成，开始使用」后会生成一份默认任务清单，之后随时可以增删任务、跳过不需要的阶段。</p>', '进入首页。', [
      '.card .stack > div:first-child', '.btn.primary.lg',
    ])

    // ---------------- 二、首页
    await page.getByRole('button', { name: '完成，开始使用' }).click()
    await page.waitForSelector('.next-card', { timeout: 15000 })
    await shot('04', 'home', '首页：下一步做什么', '<p>首页最上方是“下一步”卡片：哪所学校快到截止、还缺什么材料，点一下就直接打开对应的申请和缺失项。下面是进行中的申请、材料数量、收藏的通知，以及任务清单和近期截止。</p>', '点击卡片上的按钮会跳到对应页面。', [
      '.next-card', '.stage', '.split > div:last-child .card',
    ])
    await page.locator('.task input[type=checkbox]').first().click()
    await shot('05', 'home', '勾选任务', '<p>任务清单按阶段折叠。勾选一条任务后，它会划线，阶段右侧的进度条和“已完成 n / N”随之更新。双击任务文字可以修改，点右侧的“改”或垃圾桶可以编辑、删除。</p>', '该阶段进度从 0/7 变成 1/7。', [
      '.task input[type=checkbox]', '.stage-head .progress', '.task .title',
    ])

    // ---------------- 三、发现通知
    await nav('保研通知')
    await shot('06', 'notices', '浏览与筛选通知', '<p>「保研通知」汇集各高校研究生院、学院官网的通知。可以按关键词、地区、学校、学科、阶段、报名状态和临近截止筛选；勾选「只看收藏」只看自己收藏的公告。</p>', '列表按截止时间排序，每条显示报名状态和剩余天数。', [
      '.filter-bar input', '.filter-bar select >> nth=0', '.filter-bar select >> nth=1', '.filter-bar select >> nth=3', '.filter-bar select >> nth=7',
    ])
    await page.locator('.list-item').filter({ has: page.locator('.notice-title', { hasText: new RegExp(`^${DEMO_TITLE}$`) }) }).first().click()
    await settle(700)
    await shot('07', 'notices', '查看通知详情', '<p>点一条通知，右侧会展开详情：学校、学院、方向、申请年度、通知类别、发布时间、报名起止、申请条件（官网明文）、材料清单、报名入口和原文链接。原文只写日期时，时间一栏标注“官网未注明”。</p>', '右侧面板出现「收藏」「创建申请」「加入日程」「打开原文」四个按钮。', [
      '.right-panel .kv', '.right-panel .section-title:has-text("申请条件")', '.right-panel .section-title:has-text("材料清单")', '.right-panel button:has-text("创建申请")', '.right-panel button:has-text("打开原文")',
    ])
    await page.getByRole('tab', { name: '数据源' }).click()
    await settle(700)
    await shot('08', 'notices', '查看已接入的学校与栏目', '<p>「数据源」列出已接入的学校、栏目地址、最后成功更新时间和抓取状态。断网时仍然可以查看已缓存的通知；官网改版或链接失效时，状态会变成失败并显示原因。点「立即刷新全部」手动更新。</p>', '每行右侧可以停用、单独刷新；非内置的数据源可以删除。', [
      'button:has-text("立即刷新全部")', '.table tbody tr:first-child', '.table thead th:has-text("最后成功更新")',
    ])

    // ---------------- 四、创建申请
    await page.getByRole('tab', { name: '通知列表' }).click()
    await settle(500)
    await page.locator('.list-item').filter({ has: page.locator('.notice-title', { hasText: new RegExp(`^${DEMO_TITLE}$`) }) }).first().click()
    await settle(500)
    await page.locator('.right-panel').getByRole('button', { name: '创建申请' }).click()
    await settle(400)
    const modalCreate = page.locator('.modal').getByRole('button', { name: '创建', exact: true })
    if (await modalCreate.count()) await modalCreate.click()
    await page.waitForURL(/#\/applications\/\d+/, { timeout: 15000 })
    await settle(900)
    await shot('09', 'apply', '从通知一键创建申请', '<p>在通知详情里点「创建申请」，程序会按“学校 → 学院 → 方向或项目 → 本次申请”建立层级，并从通知预填材料清单、截止时间和报名入口。左侧是层级树，同一方向可以分别建立夏令营和预推免申请。</p>', '申请页顶部显示学校、学院、方向和批次；「材料清单」里是通知要求的材料，目前都还没有文件。', [
      '.tree', '.tabs', '.callout.err',
    ])

    // ---------------- 五、材料库
    await nav('材料库')
    await page.locator('input[type=file]').first().setInputFiles([path.join(S, '成绩单.pdf'), path.join(S, '排名证明.pdf'), path.join(S, '英语成绩.pdf')])
    await page.waitForSelector('.modal')
    await shot('10', 'materials', '导入通用材料', '<p>把成绩单、排名证明、英语成绩拖进「材料库」。导入时填写名称和类别，范围选「通用」。通用材料可以用于任何申请。文字解析和 OCR 都在本机完成，原件不会上传。</p>', '每份文件显示“已导入”，弹窗自动关闭，列表里出现三份材料。', [
      '.modal .card >> nth=0 >> input.input', '.modal .card >> nth=0 >> select', '.modal .card >> nth=0 >> .seg', '.modal .modal-foot .btn.primary',
    ])
    await page.locator('.modal').getByRole('button', { name: /导入 3 份/ }).click()
    await page.waitForSelector('.modal', { state: 'detached', timeout: 40000 })
    await settle(900)
    await shot('11', 'materials', '通用材料库', '<p>导入后的材料显示文件名、大小、页数和“被 N 个申请使用”。点开一份材料可以在右侧预览、查看解析出的文字、上传新版本或修改使用范围。</p>', '「通用材料」下出现成绩单、排名证明、英语成绩。', [
      '.main .list-item', '.tabs',
    ])
    await page.locator('input[type=file]').first().setInputFiles([path.join(S, '个人陈述-示例大学.pdf')])
    await page.waitForSelector('.modal')
    await page.locator('.modal').getByRole('button', { name: '专用', exact: true }).click()
    await settle(300)
    await page.locator('.modal').getByLabel('学校').first().selectOption({ label: '示例大学' })
    await settle(200)
    await page.locator('.modal').getByLabel('学院').first().selectOption({ label: '计算机科学与技术学院' })
    await shot('12', 'materials', '导入专用材料', '<p>写给某所学校的个人陈述要选「专用」，并绑定学校（可选学院、方向）。专用材料只会在绑定学校的申请里出现，不会出现在通用材料库、其他学校的搜索结果或选材器中。</p>', '范围下方出现学校、学院两个下拉框，并提示“专用材料只会在绑定学校的申请里出现”。', [
      '.modal [aria-label="学校"]', '.modal [aria-label="学院"]', '.modal .card >> nth=0 >> .seg', '.modal .field:has(.seg) .small',
    ])
    await page.locator('.modal').getByRole('button', { name: /导入 1 份/ }).click()
    await page.waitForSelector('.modal', { state: 'detached', timeout: 40000 })
    await settle(600)
    await page.getByRole('tab', { name: '专用材料' }).click()
    await settle(600)
    await shot('13', 'materials', '专用材料按学校分组', '<p>「专用材料」按学校分组显示。同一份材料可以绑定多所学校，每所学校下面都会出现它。</p>', '示例大学下面出现“个人陈述”，并带有“专用”标签。', [
      '.main .list-item', '.main .tag.accent',
    ])

    // 回到申请，为清单选材料
    await nav('多校申请')
    await page.locator('.tree-node', { hasText: '预推免' }).first().click()
    await settle(700)
    await page.getByRole('tab', { name: /材料清单/ }).click()
    await settle(600)
    const row = (name) => page.locator('.item-row', { hasText: name }).first()
    await row('成绩单').getByRole('button', { name: '选择', exact: true }).click()
    await page.waitForSelector('.modal')
    await shot('14', 'materials', '在申请里选择材料', '<p>在申请的「材料清单」里点「选择」，选材器只列出通用材料和本申请有权使用的专用材料。勾选后点「确定」。同一份成绩单可以被多个申请共用。</p>', '清单项显示文件名、大小、页数和它在合成 PDF 里的起始页。', [
      '.modal .list-item:has-text("成绩单")', '.modal .list-item:has-text("个人陈述")', '.modal .modal-foot .btn.primary',
    ])
    const picks = [['成绩单', '成绩单'], ['排名证明', '排名证明'], ['个人陈述', '个人陈述'], ['英语成绩证明', '英语成绩']]
    for (const [item, material] of picks) {
      if (item !== '成绩单') {
        await row(item).getByRole('button', { name: '选择', exact: true }).click()
        await page.waitForSelector('.modal')
      }
      await page.locator('.modal .list-item', { hasText: material }).first().click()
      await page.locator('.modal').getByRole('button', { name: '确定' }).click()
      await page.waitForSelector('.modal', { state: 'detached', timeout: 15000 })
      await settle(500)
    }
    await row('两封专家推荐信').getByRole('button', { name: '补传' }).click()
    await page.waitForSelector('.modal')
    await page.locator('.modal input[type=file]').setInputFiles(path.join(S, '排名证明.pdf'))
    await shot('15', 'materials', '补传缺失的材料', '<p>还没有准备好的材料可以先留空，之后点「补传」直接上传。补传的文件默认绑定到本申请的学校，成为专用材料；也可以改成通用。</p>', '上传后清单项从“尚未选择文件”变成文件名，缺失提示消失。', [
      '.modal input[type=file]', '.modal .seg', '.modal .modal-foot .btn.primary',
    ])
    await page.locator('.modal').getByRole('button', { name: '上传', exact: true }).click()
    await page.waitForSelector('.modal', { state: 'detached', timeout: 20000 })
    await settle(1500)
    // 拖动排序：个人陈述移到成绩单之前
    await page.locator('.item-row:has-text("个人陈述") .drag-handle').first().dragTo(page.locator('.item-row:has-text("成绩单") .drag-handle').first())
    await settle(1800)
    await shot('16', 'materials', '调整顺序', '<p>按住左侧的手柄拖动，可以调整材料顺序。顺序只影响这份申请。页码按物理页计算：封面第 1 页、目录第 2 页。把个人陈述从成绩单后面拖到前面，它的起始页从第 5 页变成第 3 页。</p>', '清单项右侧的页码立即更新，目录和预览同步变化。', [
      '.item-row:has-text("个人陈述")', '.item-row:has-text("个人陈述") .page-chip', '.item-row:has-text("成绩单") .page-chip',
    ])

    // ---------------- 六、排版与导出
    await page.getByRole('tab', { name: '排版预览' }).click()
    await page.waitForSelector('.pdf-page', { timeout: 30000 })
    await settle(2500)
    await shot('17', 'layout', '实时排版预览', '<p>「排版预览」左侧是可拖动的材料清单和排版开关，右侧是实际 PDF 页面。封面、目录、页眉、页脚、页码都可以单独开关；封面可以勾选要显示的字段、添加自定义字段和校徽；页码可以设置起点、位置以及封面是否计数。</p>', '改变顺序或开关后，右侧 PDF、目录和页码立即更新。', [
      '.layout-panel > div:first-child .card:first-child', '.card:has(.card-title:has-text("封面"))', '.card:has(.card-title:has-text("页码"))', '.pdf-viewer',
    ])
    await page.getByRole('tab', { name: '导出' }).click()
    await settle(1200)
    await shot('18', 'layout', '导出前检查', '<p>「导出」提供三种方式：合成单一 PDF、原件按规则命名打成 ZIP、合成 PDF 后再压成 ZIP。导出前会列出最终的文件名和目录结构；有缺材料、超页数、文件重名等问题时会指出具体文件并给出修正入口。</p>', '「最终文件」里显示 ZIP 内的完整路径和大小。', [
      '.grid-3 .list-item >> nth=0', '.grid-3 .list-item >> nth=2', '.mono', '.btn.primary:has-text("导出")',
    ])
    await page.getByRole('button', { name: '导出', exact: true }).click()
    await settle(2500)
    await shot('19', 'layout', '导出并另存', '<p>导出成功后，记录会出现在「导出记录」里。点「另存为」可以把文件保存到你选择的位置。导出的 PDF 就是你最后预览的版本。</p>', '「导出记录」里多出一行，带时间和文件名。', [
      '.table tbody tr:first-child', '.table tbody tr:first-child .btn',
    ])

    // ---------------- 七、日程与提醒
    await nav('保研日程')
    await settle(700)
    await shot('20', 'schedule', '日程与近期截止', '<p>「保研日程」有月历、列表和邮件提醒三页。月历上陶土色是院方截止时间，蓝灰色是个人计划时间。点击日期空白处可以新建日程；点击已有日程可以标记完成、改期或删除。</p>', '从通知创建申请时，报名开始和报名截止已经自动加入日程。', [
      '.cal', '.split > div:last-child .card, .main-inner > .grid-2 > div:last-child .card', 'button:has-text("新建日程")',
    ])
    await page.getByRole('tab', { name: '邮件提醒' }).click()
    await settle(900)
    await shot('21', 'schedule', '邮件提醒', '<p>提醒通过 SMTP 邮件发送。填写邮箱服务器、账号和授权码后点「发送测试邮件」；授权码保存在系统凭据存储里，不会写入数据库，也不会上传。页面顶部清楚显示提醒服务是在运行还是已暂停。</p>', '发送记录里出现一条“测试邮件”。关闭窗口时可以选择在托盘继续运行或完全退出；关机期间错过的提醒会在下次启动时列出来。', [
      'text=提醒服务：', 'button:has-text("发送测试邮件")', 'text=发送记录',
    ])

    // ---------------- 八、AI 定位
    await nav('关于与帮助')
    await settle(600)
    await page.locator('.field:has-text("接口地址") input').first().fill(llm.base_url)
    await page.locator('.field:has-text("模型名") input').first().fill(llm.model)
    await page.locator('.field:has-text("密钥") input').first().fill('demo-key')
    await shot('22', 'ai', '配置 AI 接口', '<p>AI 功能通过远程模型接口运行。在「关于与帮助 → AI 接口」填写接口地址（OpenAI 兼容的 /v1/chat/completions 基础地址）、模型名和密钥并保存。接口没有配置时，定位和问答不可用，其余功能不受影响。</p>', '接口状态从“未配置”变成“已配置”。', [
      '.field:has-text("接口地址")', '.field:has-text("模型名")', '.field:has-text("密钥")', 'button:has-text("保存 AI 接口设置")',
    ])
    await page.getByRole('button', { name: /保存 AI 接口设置/ }).click()
    await settle(4200)  // 等提示消失，避免遮挡截图
    await nav('AI 定位')
    await page.getByRole('button', { name: '开始定位' }).click()
    await page.waitForSelector('.tool-card', { timeout: 30000 })
    await page.waitForFunction(() => document.querySelectorAll('.tool-card').length >= 4 && document.querySelector('.bubble.ai'), null, { timeout: 60000 })
    await shot('23', 'ai', '定位过程：工具活动与流式回答', '<p>点「开始定位」后，右侧「工具活动」会按时间列出每一步：读取档案、检索本地通知、比对条件、核对招生简章原文。工具一开始就显示“正在核对某学院招生简章原文”，返回后才显示来源、结果摘要和耗时；回答正文逐段出现。</p>', '工具卡片依次出现“运行中 → 完成”，正文在整段回答完成前就能读到。', [
      '.tool-card >> nth=0', '.tool-card:has-text("核对")', '.bubble.ai',
    ])
    await page.waitForSelector('.rec', { timeout: 90000 })
    await settle(1500)
    await shot('24', 'ai', '定位结果与建议', '<p>回答完成后，下方给出结构化建议：每条包含学校、学院、方向和批次，满足的硬性条件（官网明文）、缺少的证据、匹配理由（AI 判断）、官方来源与资料年份，以及下一步行动。证据不足或没有核对到原文时，状态显示“待核实”。</p>', '点「建立申请」可以按这条建议直接创建申请。', [
      '.tool-card:has(.source)', '.bubble.ai', '.rec', '.rec .cond', '.rec .btn.primary',
    ])

    // ---------------- 九、确认与归档
    await nav('多校申请')
    await page.locator('.tree-node', { hasText: '预推免' }).first().click()
    await settle(600)
    await page.locator('.card select.select.sm').first().selectOption('已确认')
    await settle(700)
    await page.getByRole('button', { name: '已录取', exact: true }).click()
    await settle(500)
    await shot('25', 'finish', '记录最终去向', '<p>收到待录取通知并在推免服务系统确认后，把申请状态改成「已确认」，并在「结果」里选择“已录取”。状态会显示在首页和申请列表里。</p>', '申请标题旁的状态变成“已确认”。', [
      '.card select.select.sm', '.field:has-text("结果")',
    ])
    await page.getByRole('button', { name: '归档', exact: true }).click()
    await settle(900)
    await shot('26', 'finish', '归档其余申请', '<p>不再需要的申请可以「归档」，它不再出现在首页的进行中列表里，数据仍然保留。同一方向下可以保留夏令营和预推免两份申请作为记录。</p>', '层级树里该申请旁边出现“已归档”标签。', [
      '.tree-node.active', '.tree-node:has-text("已归档")',
    ])

    // ---------------- 十、数据与隐私、关于
    await nav('数据与隐私')
    await settle(900)
    await shot('27', 'data', '数据与隐私', '<p>「数据与隐私」写明同步的用途，并展示实际将要上传的字段。基本档案和 AI 对话分别授权；只同步白名单里的文本，材料原件、OCR 正文、本地路径和邮箱凭据永远不上传。AI 回答引用了材料原文时，会先移除对应内容再同步，无法可靠移除的消息整条留在本机。</p>', '两个授权都关闭时，页面显示“没有任何待传内容”。', [
      '.consent-card >> nth=0', '.consent-card >> nth=1', '.json-preview', '.section-title:has-text("本地备份与恢复")',
    ])
    await nav('关于与帮助')
    await settle(700)
    await shot('28', 'data', '关于与帮助', '<p>「关于与帮助」列出版本、包体大小、实测环境、已知限制、数据目录和术语表。确认录取后，建议在这里或「数据与隐私」做一次本地备份；升级或移动 EXE 后，数据仍然在原来的用户目录里。</p>', '页面底部是术语表，悬停在正文里的术语上也会显示解释。', [
      '.card:has-text("版本信息")', '.card:has-text("已知限制")', '.card:has-text("术语表")',
    ])
  } catch (e) {
    problems.push(`[script] ${e.message.split('\n')[0]}`)
    await page.screenshot({ path: path.join(shotDir, 'error.png'), scale: 'css' })
  } finally {
    fs.writeFileSync(path.join(outDir, 'steps.json'), JSON.stringify({ sections: SECTIONS, steps, problems }, null, 1))
    console.log('steps', steps.length, 'problems', JSON.stringify(problems, null, 1))
    await app.close()
    support.kill()
  }
  process.exit(problems.some((p) => p.startsWith('[script]')) ? 1 : 0)
}

main().catch((e) => {
  console.error(e)
  process.exit(2)
})

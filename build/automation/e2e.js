// 端到端流程：发现通知 → 创建申请 → 导入并复用材料 → 排版预览 → 导出 → 首页提醒。
// 用法：node e2e.js [数据目录]
const { _electron: electron } = require('playwright-core')
const path = require('path')
const fs = require('fs')
const os = require('os')
const { execFileSync } = require('child_process')

const ROOT = path.resolve(__dirname, '../..')
const ELECTRON = path.join(ROOT, 'electron/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron')
const dataDir = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'byq-e2e-'))
const shots = path.join(ROOT, 'build/automation/shots')
fs.mkdirSync(shots, { recursive: true })

async function main() {
  const seedOut = execFileSync(path.join(ROOT, 'backend/.venv/bin/python'), [path.join(__dirname, 'seed.py'), dataDir], { encoding: 'utf8' })
  const seed = JSON.parse(seedOut.trim().split('\n').pop())
  const S = seed.samples
  const app = await electron.launch({
    executablePath: ELECTRON,
    args: [path.join(ROOT, 'electron'), '--data-dir', dataDir],
    cwd: ROOT,
    env: { ...process.env, BYQ_HIDE: process.env.BYQ_SHOW ? '0' : '1' },
  })
  const page = await app.firstWindow()
  const errors = []
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(`[console] ${m.text()}`)
  })
  page.on('pageerror', (e) => errors.push(`[pageerror] ${e.message}`))
  page.on('response', (r) => {
    if (r.status() >= 400) console.log('HTTP', r.status(), r.url().replace(/token=[^&]+/, 'token=…'))
  })
  const shot = async (name) => {
    await page.waitForTimeout(400)
    await page.screenshot({ path: path.join(shots, `${name}.png`) })
    console.log('shot', name)
  }
  const nav = async (label) => {
    await page.locator('.sidebar .nav-item', { hasText: label }).first().click()
    await page.waitForTimeout(500)
  }
  const step = async (name, fn) => {
    try {
      await fn()
      console.log('ok  ', name)
    } catch (e) {
      errors.push(`[step:${name}] ${e.message.split('\n')[0]}`)
      await page.screenshot({ path: path.join(shots, `fail-${name}.png`) })
      console.log('FAIL', name, e.message.split('\n')[0])
    }
  }
  try {
    await page.waitForSelector('.sidebar', { timeout: 60000 })
    await page.setViewportSize({ width: 1440, height: 900 })

    await step('从通知创建申请', async () => {
      await nav('保研通知')
      await page.locator('.list-item').filter({ has: page.locator('.notice-title', { hasText: /^示例大学计算机科学与技术学院 2027 年接收推免生通知$/ }) }).first().click()
      await page.waitForTimeout(500)
      await page.locator('.right-panel').getByRole('button', { name: '创建申请' }).click()
      await page.waitForTimeout(300)
      const modalCreate = page.locator('.modal').getByRole('button', { name: '创建', exact: true })
      if (await modalCreate.count()) await modalCreate.click()
      await page.waitForURL(/#\/applications\/\d+/, { timeout: 15000 })
      await page.waitForTimeout(600)
      await shot('20-app-overview')
      await page.getByRole('tab', { name: /材料清单/ }).click()
      await page.waitForTimeout(500)
      await shot('21-app-items-prefilled')
    })

    await step('导入通用材料', async () => {
      await nav('材料库')
      await page.locator('input[type=file]').first().setInputFiles([path.join(S, '成绩单.pdf'), path.join(S, '排名证明.pdf'), path.join(S, '英语成绩.pdf')])
      await page.waitForSelector('.modal')
      await shot('22-import-modal')
      await page.locator('.modal').getByRole('button', { name: /导入 3 份/ }).click()
      await page.waitForSelector('.modal', { state: 'detached', timeout: 40000 })
      await page.waitForTimeout(800)
      await shot('23-materials-general')
    })

    await step('导入专用个人陈述', async () => {
      await page.locator('input[type=file]').first().setInputFiles([path.join(S, '个人陈述-示例大学.pdf')])
      await page.waitForSelector('.modal')
      await page.locator('.modal').getByRole('button', { name: '专用', exact: true }).click()
      await page.waitForTimeout(300)
      await page.locator('.modal').getByLabel('学校').first().selectOption({ label: '示例大学' })
      await page.waitForTimeout(200)
      await page.locator('.modal').getByLabel('学院').first().selectOption({ label: '计算机科学与技术学院' })
      await shot('24-import-dedicated')
      await page.locator('.modal').getByRole('button', { name: /导入 1 份/ }).click()
      await page.waitForSelector('.modal', { state: 'detached', timeout: 40000 })
      await page.waitForTimeout(600)
      await page.getByRole('tab', { name: '专用材料' }).click()
      await page.waitForTimeout(500)
      await shot('25-materials-dedicated')
    })

    await step('为清单选择材料', async () => {
      await nav('多校申请')
      await page.locator('.tree-node', { hasText: '预推免' }).first().click()
      await page.waitForTimeout(600)
      await page.getByRole('tab', { name: /材料清单/ }).click()
      await page.waitForTimeout(500)
      const picks = [
        ['成绩单', '成绩单'],
        ['排名证明', '排名证明'],
        ['个人陈述', '个人陈述'],
        ['英语成绩证明', '英语成绩'],
      ]
      for (const [item, material] of picks) {
        const row = page.locator('.item-row', { hasText: item }).first()
        await row.getByRole('button', { name: '选择', exact: true }).click()
        await page.waitForSelector('.modal')
        if (item === '个人陈述') await shot('26-picker')
        await page.locator('.modal .list-item', { hasText: material }).first().click()
        await page.locator('.modal').getByRole('button', { name: '确定' }).click()
        await page.waitForSelector('.modal', { state: 'detached', timeout: 15000 })
        await page.waitForTimeout(500)
      }
      // 补传：缺失的必交材料直接上传，绑定到本申请的学校
      const miss = page.locator('.item-row', { hasText: '两封专家推荐信' }).first()
      await miss.getByRole('button', { name: '补传' }).click()
      await page.waitForSelector('.modal')
      await page.locator('.modal input[type=file]').setInputFiles(path.join(S, '排名证明.pdf'))
      await shot('26b-upload')
      await page.locator('.modal').getByRole('button', { name: '上传', exact: true }).click()
      await page.waitForSelector('.modal', { state: 'detached', timeout: 20000 })
      await page.waitForTimeout(1200)
      await shot('27-app-items-filled')
    })

    await step('排版预览', async () => {
      await page.getByRole('tab', { name: '排版预览' }).click()
      await page.waitForSelector('.pdf-page', { timeout: 30000 })
      await page.waitForTimeout(2500)
      await shot('28-preview')
      const chips = await page.locator('.layout-panel .page-chip').allInnerTexts()
      console.log('page chips', chips)
    })

    await step('导出', async () => {
      await page.getByRole('tab', { name: '导出' }).click()
      await page.waitForTimeout(1000)
      await shot('29-export-check')
      await page.getByRole('button', { name: '导出', exact: true }).click()
      await page.waitForTimeout(2500)
      await shot('30-export-done')
    })

    await step('首页提醒与日程', async () => {
      await nav('首页')
      await shot('31-home-with-app')
      await nav('保研日程')
      await shot('32-schedule')
    })
  } finally {
    console.log('ERRORS', JSON.stringify(errors, null, 1))
    await app.close()
  }
  process.exit(errors.length ? 1 : 0)
}

main().catch((e) => {
  console.error(e)
  process.exit(2)
})

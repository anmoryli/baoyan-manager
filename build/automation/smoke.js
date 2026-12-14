// 端到端冒烟：启动桌面外壳（开发模式，窗口隐藏），走一遍主要页面并截图，收集控制台错误。
// 用法：node smoke.js [数据目录]
const { _electron: electron } = require('playwright-core')
const path = require('path')
const fs = require('fs')
const os = require('os')
const { execFileSync } = require('child_process')

const ROOT = path.resolve(__dirname, '../..')
const ELECTRON = path.join(ROOT, 'electron/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron')
const dataDir = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'byq-smoke-'))
const shots = path.join(ROOT, 'build/automation/shots')
fs.mkdirSync(shots, { recursive: true })

async function main() {
  const seedOut = execFileSync(path.join(ROOT, 'backend/.venv/bin/python'), [path.join(__dirname, 'seed.py'), dataDir], { encoding: 'utf8' })
  const seed = JSON.parse(seedOut.trim().split('\n').pop())
  console.log('seeded', seed)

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
  const shot = async (name) => {
    await page.waitForTimeout(350)
    await page.screenshot({ path: path.join(shots, `${name}.png`) })
    console.log('shot', name)
  }
  try {
    console.log('window url', page.url())
    try {
      await page.waitForSelector('.sidebar', { timeout: Number(process.env.BYQ_WAIT || 30000) })
    } catch (e) {
      console.log('BODY', (await page.evaluate(() => document.body ? document.body.innerText.slice(0, 600) : 'no body')).replace(/\n/g, ' | '))
      console.log('HTML', (await page.content()).slice(0, 500))
      throw e
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await shot('01-home')

    const nav = async (label, name) => {
      await page.locator('.sidebar .nav-item', { hasText: label }).first().click()
      await page.waitForTimeout(500)
      await shot(name)
    }
    await nav('保研通知', '02-notices')
    await page.locator('.list-item').first().click()
    await page.waitForTimeout(600)
    await shot('03-notice-detail')
    await nav('材料库', '04-materials')
    await nav('多校申请', '05-applications')
    await nav('保研日程', '06-schedule')
    await nav('AI 定位', '07-ai')
    await nav('使用手册', '08-manual')
    await nav('数据与隐私', '09-privacy')
    await nav('关于与帮助', '10-about')
  } catch (e) {
    errors.push(`[script] ${e.message}`)
    try {
      await page.screenshot({ path: path.join(shots, 'error.png') })
    } catch (_) {}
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

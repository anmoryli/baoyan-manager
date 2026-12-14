// 在独立的演示数据目录运行，避免向真实模型发送问题。
const { chromium } = require('playwright-core')
const assert = require('node:assert/strict')
const { spawn, execFileSync } = require('node:child_process')
const path = require('node:path')
const fs = require('node:fs')
const os = require('node:os')
const readline = require('node:readline')

const root = path.resolve(__dirname, '../..')
const python = path.join(root, 'resources/backend/python/python.exe')
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'byq-advisor-'))
const env = {
  ...process.env,
  PYTHONUTF8: '1',
  PYTHONPATH: ['backend', 'resources/backend/site-packages'].map(dir => path.join(root, dir)).join(path.delimiter),
  BYQ_DATA_DIR: data,
  BYQ_RESOURCES_DIR: path.join(root, 'build/win/resources'),
  NO_PROXY: 'localhost,127.0.0.1',
}
const model = `import os,runpy,sys
from tests.fakes import FakeLlm
model=FakeLlm(token_delay=0.035,use_tools=False,answer=('先核对材料清单。'+chr(10))*120+'测试结束')
os.environ.update(BYQ_AI_BASE_URL=model.base_url,BYQ_AI_API_KEY='test',BYQ_AI_MODEL='fake-model')
sys.argv=['byq','--no-services']
runpy.run_module('byq',run_name='__main__')`

async function check(page, url) {
  await page.goto(url + '/#/ai')
  const input = page.getByLabel('输入问题')
  const messages = page.locator('.advisor-messages')
  const composer = page.locator('.composer')
  const bottomGap = async () => {
    const box = await composer.boundingBox()
    const gap = page.viewportSize().height - box.y - box.height
    assert(gap > 0 && gap < 65, '输入框应在窗口底部')
    assert(await page.locator('main').evaluate(el => el.scrollHeight <= el.clientHeight), '整页不应跟随消息滚动')
    return gap
  }
  await input.waitFor()
  await bottomGap()
  await input.fill('材料有哪些')
  await input.press('Shift+Enter')
  assert((await input.inputValue()).endsWith('\n'))
  await input.press('Enter')

  // 收到开头就刷新。重连后逐段计数，检查缺字和重复拼接。
  const answer = page.locator('.bubble.ai')
  await answer.getByText(/先核对材料/).first().waitFor()
  await page.reload()
  await answer.getByText(/测试结束/).first().waitFor()
  assert.equal((await answer.innerText()).split('先核对材料清单。').length - 1, 120)

  for (const [width, height] of [[1080, 600], [1366, 768], [1920, 1080]]) {
    await page.setViewportSize({ width, height })
    const gap = await bottomGap()
    await input.fill('多行草稿\n'.repeat(20))
    assert(Math.abs(await bottomGap() - gap) < 1)
    await input.fill('')
    // 让窗口调整和草稿收起完成后再模拟向上翻阅。
    await messages.evaluate(el => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => {
      el.scrollTop = 0
      resolve()
    }))))
    assert(await messages.evaluate(el => el.scrollHeight > el.clientHeight + 60))
    await page.getByText('回到最新', { exact: true }).first().click({ timeout: 3500 })
    assert(await messages.evaluate(el => el.scrollHeight - el.clientHeight - el.scrollTop < 2))
    assert(Math.abs(await bottomGap() - gap) < 1)
  }
}

async function main() {
  execFileSync(python, [path.join(__dirname, 'seed.py'), data], { cwd: root, env })
  const server = spawn(python, ['-c', model], { cwd: root, env, windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'] })
  let browser
  try {
    for await (const line of readline.createInterface({ input: server.stdout })) {
      if (!line.startsWith('BYQ_READY ')) continue
      browser = await chromium.launch({ channel: 'msedge' })
      const page = await browser.newPage()
      page.setDefaultTimeout(45000)
      await check(page, line.split(' ')[1])
      console.log('AI 对话布局、换行、刷新续接和回到底部检查通过')
      return
    }
    throw new Error('测试后端启动失败')
  } finally {
    server.kill()
    await browser?.close()
  }
}
main().catch(error => {
  console.error(error)
  process.exitCode = 1
})

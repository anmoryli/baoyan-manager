'use strict'
/**
 * 保研全流程管理 —— 桌面外壳。
 * 负责：启动本机 Flask 后端（只监听 127.0.0.1）、创建窗口、单实例、托盘、
 * 关闭行为、DOCX→PDF 本地转换、文件对话框。
 */
const { app, BrowserWindow, Tray, Menu, ipcMain, shell, dialog, nativeImage, Notification } = require('electron')
const { spawn } = require('child_process')
const path = require('path')
const fs = require('fs')
const http = require('http')
const crypto = require('crypto')

const APP_NAME = '保研全流程管理'
const isDev = !app.isPackaged

function argValue(name) {
  const i = process.argv.indexOf(name)
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : null
}

const dataDir = argValue('--data-dir') || app.getPath('userData')
const resourcesDir = isDev ? path.join(__dirname, '..', 'resources') : process.resourcesPath
const logDir = path.join(dataDir, 'logs')
fs.mkdirSync(logDir, { recursive: true })
const logFile = path.join(logDir, 'electron.log')

function log(...parts) {
  const line = `[${new Date().toISOString()}] ${parts.map((p) => (typeof p === 'string' ? p : JSON.stringify(p))).join(' ')}\n`
  try {
    fs.appendFileSync(logFile, line)
  } catch (_) {}
  if (isDev) process.stdout.write(line)
}

const settingsFile = path.join(dataDir, 'shell-settings.json')
function loadSettings() {
  try {
    return { closeBehavior: 'ask', ...JSON.parse(fs.readFileSync(settingsFile, 'utf8')) }
  } catch (_) {
    return { closeBehavior: 'ask' }
  }
}
function saveSettings() {
  try {
    fs.writeFileSync(settingsFile, JSON.stringify(settings, null, 2))
  } catch (error) {
    log('保存桌面设置失败', error.message)
    throw error
  }
}
let settings = loadSettings()

let closeReader
let win = null
let tray = null
let backend = null
let backendPort = 0
let quitting = false
let trayAvailable = false
const token = crypto.randomBytes(24).toString('hex')

// ---------------------------------------------------------------- 单实例
if (!app.requestSingleInstanceLock()) {
  app.quit()
  process.exit(0)
}
app.on('second-instance', () => {
  showWindow()
})

// ---------------------------------------------------------------- 后端
function backendSpec() {
  if (isDev) {
    const py = process.env.BYQ_PYTHON || path.join(__dirname, '..', 'backend', '.venv', 'bin', 'python')
    return {
      cmd: py,
      args: ['-m', 'byq', '--port', '0', '--data-dir', dataDir, '--resources-dir', resourcesDir],
      cwd: path.join(__dirname, '..', 'backend'),
      env: {},
    }
  }
  // 发布版：自带 Windows 版 Python 运行时与全部依赖，无需目标机器安装 Python
  const dir = path.join(resourcesDir, 'backend')
  return {
    cmd: path.join(dir, 'python', 'python.exe'),
    args: ['-m', 'byq', '--port', '0', '--data-dir', dataDir, '--resources-dir', resourcesDir],
    cwd: path.join(dir, 'app'),
    env: {
      PYTHONPATH: [path.join(dir, 'app'), path.join(dir, 'site-packages')].join(path.delimiter),
      PYTHONNOUSERSITE: '1',
      PYTHONUTF8: '1',
      PYTHONIOENCODING: 'utf-8',
    },
  }
}

function health(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/api/health', timeout: 1500, headers: { 'X-Byq-Token': token } }, (res) => {
      res.resume()
      resolve(res.statusCode === 200)
    })
    req.on('error', () => resolve(false))
    req.on('timeout', () => {
      req.destroy()
      resolve(false)
    })
  })
}

function startBackend() {
  return new Promise((resolve, reject) => {
    const spec = backendSpec()
    log('starting backend', spec.cmd)
    const out = fs.openSync(path.join(logDir, 'backend-stdout.log'), 'a')
    const child = spawn(spec.cmd, spec.args, {
      cwd: spec.cwd,
      env: { ...process.env, BYQ_TOKEN: token, BYQ_DATA_DIR: dataDir, BYQ_RESOURCES_DIR: resourcesDir, PYTHONUNBUFFERED: '1', ...(spec.env || {}) },
      windowsHide: true,
      stdio: ['ignore', 'pipe', out],
    })
    backend = child
    let settled = false
    const finish = (port) => {
      if (settled) return
      settled = true
      backendPort = port
      resolve(port)
    }
    let buf = ''
    child.stdout.on('data', (d) => {
      buf += d.toString()
      const m = buf.match(/BYQ_READY\s+http:\/\/127\.0\.0\.1:(\d+)/)
      if (m) finish(Number(m[1]))
    })
    child.on('exit', (code) => {
      log('backend exited', code)
      backend = null
      if (!settled) reject(new Error(`后端启动失败（退出码 ${code}），详见 ${path.join(logDir, 'backend-stdout.log')}`))
    })
    child.on('error', (e) => {
      if (!settled) reject(e)
    })
    // 兜底：轮询健康检查
    const started = Date.now()
    const poll = async () => {
      while (!settled && Date.now() - started < 90000) {
        await new Promise((r) => setTimeout(r, 700))
        if (child.exitCode !== null) return
        for (let p = 0; p < 0; p++) void p
      }
      if (!settled) reject(new Error('后端启动超时'))
    }
    poll()
  })
}

function stopBackend() {
  if (!backend) return
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(backend.pid), '/T', '/F'], { windowsHide: true })
    } else {
      backend.kill('SIGTERM')
    }
  } catch (_) {}
  backend = null
}

// ---------------------------------------------------------------- 窗口
function createWindow() {
  const iconPath = path.join(__dirname, 'build', process.platform === 'win32' ? 'icon.ico' : 'icon.png')
  win = new BrowserWindow({
    width: 1380,
    height: 900,
    minWidth: 1080,
    minHeight: 680,
    title: APP_NAME,
    backgroundColor: '#faf9f5',
    show: false,
    autoHideMenuBar: true,
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
    },
  })
  win.setMenuBarVisibility(false)
  win.webContents.on('did-finish-load', () => log('did-finish-load', win.webContents.getURL()))
  win.webContents.on('did-fail-load', (_e, code, desc, url) => log('did-fail-load', code, desc, url))
  win.webContents.on('render-process-gone', (_e, d) => log('render-process-gone', d))
  win.webContents.on('console-message', (_e, level, message, line, source) => {
    if (level >= 2) log('renderer-console', message, source + ':' + line)
  })
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url)) shell.openExternal(url)
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (e, url) => {
    if (!url.startsWith(`http://127.0.0.1:${backendPort}/`)) {
      e.preventDefault()
      if (/^https?:/i.test(url)) shell.openExternal(url)
    }
  })
  win.webContents.session.setPermissionRequestHandler((_wc, _perm, cb) => cb(false))
  win.once('ready-to-show', () => {
    if (process.env.BYQ_HIDE !== '1') win.show()
  })
  win.on('close', (e) => {
    if (quitting) return
    e.preventDefault()
    handleClose()
  })
  win.webContents.on('did-start-navigation', (_event, _url, inPlace, mainFrame) => {
    if (mainFrame && !inPlace) closeReader()
  })
  win.webContents.on('render-process-gone', closeReader)
  win.on('closed', () => {
    closeReader()
    win = null
  })
  win.loadFile(path.join(__dirname, 'splash.html'))
}

function showWindow() {
  if (!win) return
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function hideToTray() {
  if (win) win.hide()
  if (tray) {
    tray.displayBalloon?.({ title: APP_NAME, content: '仍在托盘运行，提醒服务继续工作。' })
  }
}

async function handleClose() {
  const mode = settings.closeBehavior
  if (mode === 'tray' && trayAvailable) return hideToTray()
  if (mode === 'quit' || !trayAvailable) {
    quitting = true
    return app.quit()
  }
  const { response, checkboxChecked } = await dialog.showMessageBox(win, {
    type: 'question',
    title: APP_NAME,
    message: '关闭窗口时要做什么？',
    detail: '在托盘继续运行：提醒服务继续工作，窗口关闭后仍会按时发送邮件提醒。\n完全退出：停止提醒服务；关闭期间错过的提醒会在下次启动时列出。',
    buttons: ['在托盘继续运行', '完全退出', '取消'],
    defaultId: 0,
    cancelId: 2,
    checkboxLabel: '记住我的选择',
    noLink: true,
  })
  if (response === 2) return
  const chosen = response === 0 ? 'tray' : 'quit'
  if (checkboxChecked) {
    settings.closeBehavior = chosen
    saveSettings()
  }
  if (chosen === 'tray') hideToTray()
  else {
    quitting = true
    app.quit()
  }
}

function createTray() {
  try {
    const p = path.join(__dirname, 'build', 'icon.png')
    if (!fs.existsSync(p)) return
    const img = nativeImage.createFromPath(p)
    const icon = img.resize({ width: process.platform === 'darwin' ? 18 : 20, height: process.platform === 'darwin' ? 18 : 20 })
    if (process.platform === 'darwin') icon.setTemplateImage(true)
    tray = new Tray(icon)
    tray.setToolTip(APP_NAME)
    const menu = Menu.buildFromTemplate([
      { label: '显示主窗口', click: showWindow },
      { type: 'separator' },
      {
        label: '完全退出',
        click: () => {
          quitting = true
          app.quit()
        },
      },
    ])
    tray.setContextMenu(menu)
    tray.on('click', showWindow)
    trayAvailable = true
  } catch (e) {
    log('tray unavailable', String(e))
    trayAvailable = false
  }
}

// ---------------------------------------------------------------- DOCX → PDF
async function convertDocx(src, dst) {
  let w = null
  try {
    if (!fs.existsSync(src)) throw new Error('源文件不存在')
    const b64 = fs.readFileSync(src).toString('base64')
    w = new BrowserWindow({ show: false, webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: false } })
    await w.loadFile(path.join(__dirname, 'docx-convert.html'))
    const ok = await w.webContents.executeJavaScript(`window.__renderDocx(${JSON.stringify(b64)})`, true)
    if (!ok) throw new Error('文档渲染失败')
    const pdf = await w.webContents.printToPDF({
      pageSize: 'A4',
      printBackground: true,
      margins: { marginType: 'custom', top: 0.5, bottom: 0.5, left: 0.55, right: 0.55 },
    })
    fs.mkdirSync(path.dirname(dst), { recursive: true })
    fs.writeFileSync(dst, pdf)
    return { ok: true }
  } catch (e) {
    log('convertDocx failed', String(e && e.message ? e.message : e))
    return { ok: false, error: String(e && e.message ? e.message : e) }
  } finally {
    if (w) w.destroy()
  }
}

// ---------------------------------------------------------------- IPC
function registerIpc() {
  closeReader = require('./notice-reader').installReader(() => win, log)
  // 只在松开分隔条或键盘调整后写入当前用户的桌面设置。
  const panes = new Set(['navigation', 'detail', 'notice', 'conversations', 'schools', 'layout', 'manual', 'calendar', 'planner'])
  ipcMain.handle('byq:pane-width', (event, pane, width) => {
    if (event.sender !== win?.webContents || !panes.has(pane)) throw Error('未知侧栏')
    if (width === undefined) return settings.paneWidths?.[pane]
    if (!Number.isInteger(width) || width < 100 || width > 1600) throw Error('侧栏宽度不合法')
    settings.paneWidths = { ...settings.paneWidths, [pane]: width }
    saveSettings()
    return width
  })
  ipcMain.handle('byq:openExternal', (_e, url) => {
    if (typeof url === 'string' && /^https?:\/\//i.test(url)) shell.openExternal(url)
  })
  ipcMain.handle('byq:saveFile', async (_e, defaultName) => {
    const r = await dialog.showSaveDialog(win, { defaultPath: path.join(app.getPath('downloads'), String(defaultName || '导出文件')), title: '另存为' })
    return r.canceled ? null : r.filePath
  })
  ipcMain.handle('byq:chooseFile', async (_e, opts) => {
    const r = await dialog.showOpenDialog(win, { properties: ['openFile'], title: (opts && opts.title) || '选择文件', filters: (opts && opts.filters) || [{ name: '所有文件', extensions: ['*'] }] })
    return r.canceled ? null : r.filePaths[0]
  })
  ipcMain.handle('byq:chooseImage', async () => {
    const r = await dialog.showOpenDialog(win, { properties: ['openFile'], title: '选择校徽图片', filters: [{ name: '图片', extensions: ['png', 'jpg', 'jpeg', 'bmp', 'webp'] }] })
    return r.canceled ? null : r.filePaths[0]
  })
  ipcMain.handle('byq:copyFile', (_e, src, dst) => {
    try {
      fs.mkdirSync(path.dirname(dst), { recursive: true })
      fs.copyFileSync(src, dst)
      return true
    } catch (_) {
      return false
    }
  })
  ipcMain.handle('byq:convertDocx', (_e, src, dst) => convertDocx(src, dst))
  ipcMain.handle('byq:appInfo', () => ({
    version: app.getVersion(),
    platform: process.platform,
    arch: process.arch,
    dataDir,
    resourcesDir,
    closeBehavior: settings.closeBehavior,
    tray: trayAvailable,
    electron: process.versions.electron,
  }))
  ipcMain.handle('byq:setCloseBehavior', (_e, mode, remember) => {
    if (remember && (mode === 'tray' || mode === 'quit' || mode === 'ask')) {
      settings.closeBehavior = mode
      saveSettings()
    }
  })
  ipcMain.handle('byq:hideToTray', () => hideToTray())
  ipcMain.handle('byq:quit', () => {
    quitting = true
    app.quit()
  })
  ipcMain.handle('byq:capture', async (_e, outPath) => {
    if (!win) return null
    const img = await win.webContents.capturePage()
    const target = outPath || path.join(dataDir, 'captures', `capture-${Date.now()}.png`)
    fs.mkdirSync(path.dirname(target), { recursive: true })
    fs.writeFileSync(target, img.toPNG())
    return target
  })
  ipcMain.handle('byq:notify', (_e, title, body) => {
    if (Notification.isSupported()) new Notification({ title: String(title || APP_NAME), body: String(body || '') }).show()
  })
  ipcMain.handle('byq:ready', () => ({ port: backendPort, token, dataDir }))
}

// ---------------------------------------------------------------- 启动
app.whenReady().then(async () => {
  registerIpc()
  createWindow()
  createTray()
  try {
    await startBackend()
    // 确认服务真正可用后再载入界面
    let healthy = false
    for (let i = 0; i < 60 && !healthy; i++) {
      healthy = await health(backendPort)
      if (!healthy) await new Promise((r) => setTimeout(r, 250))
    }
    if (!healthy) throw new Error('本机服务已启动但健康检查未通过')
    log('backend ready on port', backendPort)
    try {
      fs.writeFileSync(path.join(dataDir, 'runtime.json'), JSON.stringify({ port: backendPort, token, pid: process.pid, startedAt: new Date().toISOString() }))
    } catch (_) {}
    win.loadURL(`http://127.0.0.1:${backendPort}/?token=${token}`)
  } catch (e) {
    log('backend failed', String(e && e.message ? e.message : e))
    win.loadFile(path.join(__dirname, 'error.html'), { query: { msg: String(e && e.message ? e.message : e), log: logDir } })
    win.show()
  }
})

app.on('activate', () => showWindow())
app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})
app.on('before-quit', () => {
  quitting = true
  stopBackend()
})
process.on('exit', stopBackend)

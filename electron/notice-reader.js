'use strict'
const { WebContentsView, session, ipcMain } = require('electron')
const { isIP } = require('node:net')

// 原文在单独的沙盒里打开，不加载学生端 preload，也不共享登录信息。
function publicPage(value) {
  if (!URL.canParse(value)) return false
  const url = new URL(value)
  const host = url.hostname.replace(/\.$/, '')
  return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password &&
    host.includes('.') && !host.endsWith('.localhost') && !host.endsWith('.local') &&
    !isIP(host) && !host.startsWith('[')
}

function installReader(getWindow, log) {
  let current
  const isolated = session.fromPartition('notice-reader')
  isolated.setPermissionRequestHandler((_wc, _permission, callback) => callback(false))
  isolated.setPermissionCheckHandler(() => false)
  isolated.on('will-download', event => event.preventDefault())
  isolated.webRequest.onBeforeRequest(({ url }, next) => {
    const network = /^https?:/i.test(url)
    next({ cancel: network ? !publicPage(url) : !/^(data|blob|about|chrome-extension):/i.test(url) })
  })

  function close() {
    if (!current) return
    const { view, owner } = current
    current = null
    if (!owner.isDestroyed()) owner.contentView.removeChildView(view)
    if (!view.webContents.isDestroyed()) view.webContents.close()
  }

  ipcMain.handle('byq:reader-open', async (event, id, url) => {
    const owner = getWindow()
    if (!owner || event.sender !== owner.webContents || event.senderFrame !== owner.webContents.mainFrame ||
        typeof url !== 'string' || !publicPage(url)) throw Error('原文地址不可用')
    close()
    const view = new WebContentsView({ webPreferences: {
      session: isolated, sandbox: true, contextIsolation: true, nodeIntegration: false,
      webSecurity: true, navigateOnDragDrop: false, spellcheck: false,
    } })
    const page = view.webContents
    current = { view, id, owner }
    view.setVisible(false)
    owner.contentView.addChildView(view)
    page.setWindowOpenHandler(() => ({ action: 'deny' }))
    // 点击原文中的其他链接时，留在原始文章，避免详情页悄悄换成另一份通知。
    page.on('will-navigate', event => event.preventDefault())
    page.on('will-redirect', (event, target) => {
      if (!publicPage(target)) event.preventDefault()
    })
    try {
      await page.loadURL(url)
      if (current?.view !== view) return
      return page.getURL()
    } catch (err) {
      if (current?.view !== view) return
      log('通知原文加载失败', new URL(url).hostname, err.code)
      close()
      throw Error('暂时无法加载原文，请重试或在浏览器中打开。')
    }
  })
  // 只接受主窗口当前这条通知的位置。拖动、切换或关闭后旧消息自动失效。
  ipcMain.on('byq:reader-layout', (event, id, box) => {
    if (!current || current.id !== id || event.sender !== current.owner.webContents) return
    if (!box) return current.view.setVisible(false)
    const { view, owner } = current
    const scale = owner.webContents.getZoomFactor()
    const [width, height] = owner.getContentSize()
    const x = Math.max(0, Math.round(box.x * scale))
    const y = Math.max(0, Math.round(box.y * scale))
    const w = Math.min(width - x, Math.round(box.width * scale))
    const h = Math.min(height - y, Math.round(box.height * scale))
    if (![x, y, w, h].every(Number.isFinite) || w < 1 || h < 1) return view.setVisible(false)
    view.setBounds({ x, y, width: w, height: h })
    view.webContents.setZoomFactor(box.zoom)
    view.setVisible(true)
  })
  ipcMain.on('byq:reader-close', (event, id) => {
    if (current?.id === id && event.sender === current.owner.webContents) close()
  })
  return close
}
module.exports = { installReader }

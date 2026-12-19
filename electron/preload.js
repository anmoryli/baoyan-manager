'use strict'
const { contextBridge, ipcRenderer } = require('electron')

// 只向页面暴露必要的能力；页面无法直接访问 Node。
contextBridge.exposeInMainWorld('byq', {
  paneWidth: (pane, width) => ipcRenderer.invoke('byq:pane-width', pane, width),
  reader: {
    open: (id, url) => ipcRenderer.invoke('byq:reader-open', id, url),
    layout: (id, box) => ipcRenderer.send('byq:reader-layout', id, box),
    close: id => ipcRenderer.send('byq:reader-close', id),
  },
  openExternal: (url) => ipcRenderer.invoke('byq:openExternal', url),
  saveFile: (defaultName) => ipcRenderer.invoke('byq:saveFile', defaultName),
  chooseFile: (opts) => ipcRenderer.invoke('byq:chooseFile', opts),
  chooseImage: () => ipcRenderer.invoke('byq:chooseImage'),
  copyFile: (src, dest) => ipcRenderer.invoke('byq:copyFile', src, dest),
  convertDocx: (src, dst) => ipcRenderer.invoke('byq:convertDocx', src, dst),
  appInfo: () => ipcRenderer.invoke('byq:appInfo'),
  setCloseBehavior: (mode, remember) => ipcRenderer.invoke('byq:setCloseBehavior', mode, remember),
  hideToTray: () => ipcRenderer.invoke('byq:hideToTray'),
  quit: () => ipcRenderer.invoke('byq:quit'),
  capture: (outPath) => ipcRenderer.invoke('byq:capture', outPath),
  notify: (title, body) => ipcRenderer.invoke('byq:notify', title, body),
  ready: () => ipcRenderer.invoke('byq:ready'),
})

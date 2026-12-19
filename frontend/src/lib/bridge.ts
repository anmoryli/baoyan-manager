// 桌面外壳（Electron）提供的能力；浏览器开发模式下自动降级。
declare global {
  interface Window {
    byq?: {
      paneWidth: (pane: string, width?: number) => Promise<number | undefined>
      reader?: {
        open: (id: string, url: string) => Promise<string | undefined>
        layout: (id: string, box: { x: number; y: number; width: number; height: number; zoom: number } | null) => void
        close: (id: string) => void
      }
      openExternal: (url: string) => void
      saveFile: (defaultName: string) => Promise<string | null>
      chooseFile: (opts?: { filters?: any[]; title?: string }) => Promise<string | null>
      chooseImage: () => Promise<string | null>
      copyFile: (src: string, dest: string) => Promise<boolean>
      convertDocx: (src: string, dst: string) => Promise<{ ok: boolean; error?: string }>
      appInfo: () => Promise<{ version: string; platform: string; dataDir: string; resourcesDir: string; closeBehavior: string; tray: boolean }>
      setCloseBehavior: (mode: 'ask' | 'tray' | 'quit', remember: boolean) => Promise<void>
      hideToTray: () => void
      quit: () => void
      capture: (name: string) => Promise<string | null>
      notify: (title: string, body: string) => void
    }
  }
}

export const hasShell = typeof window !== 'undefined' && !!window.byq

export function openExternal(url: string) {
  if (!url) return
  if (window.byq?.openExternal) window.byq.openExternal(url)
  else window.open(url, '_blank', 'noopener')
}

export async function saveFile(defaultName: string): Promise<string | null> {
  if (window.byq?.saveFile) return window.byq.saveFile(defaultName)
  return null
}

export async function chooseFile(opts?: { filters?: { name: string; extensions: string[] }[]; title?: string }): Promise<string | null> {
  if (window.byq?.chooseFile) return window.byq.chooseFile(opts)
  return null
}

export async function chooseImage(): Promise<string | null> {
  if (window.byq?.chooseImage) return window.byq.chooseImage()
  return null
}

export async function copyFile(src: string, dest: string): Promise<boolean> {
  if (window.byq?.copyFile) return window.byq.copyFile(src, dest)
  return false
}

export async function convertDocx(src: string, dst: string): Promise<{ ok: boolean; error?: string }> {
  if (window.byq?.convertDocx) return window.byq.convertDocx(src, dst)
  return { ok: false, error: '当前环境没有桌面外壳，无法转换 DOCX' }
}

export async function appInfo() {
  if (window.byq?.appInfo) return window.byq.appInfo()
  return { version: 'dev', platform: 'web', dataDir: '', resourcesDir: '', closeBehavior: 'ask', tray: false }
}

export async function setCloseBehavior(mode: 'ask' | 'tray' | 'quit', remember: boolean) {
  await window.byq?.setCloseBehavior?.(mode, remember)
}

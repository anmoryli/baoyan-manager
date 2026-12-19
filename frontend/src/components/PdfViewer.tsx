import { ResizeHandle } from './ResizeHandle'
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from 'lucide-react'
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { fetchBuffer } from '../lib/api'
import { cx } from '../lib/format'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

type Props = {
  /** 后端文件路径（带令牌）；变化时重新载入 */
  src: string
  /** single：单页翻看；scroll：连续滚动全部页面 */
  mode?: 'single' | 'scroll'
  page?: number
  onPageChange?: (page: number) => void
  onLoaded?: (info: { pages: number }) => void
  width?: number
  className?: string
}

/** 用 pdf.js 渲染后端生成的真实 PDF 页面（与导出文件完全一致）。 */
export function PdfViewer({ src, mode = 'single', page = 1, onPageChange, onLoaded, width = 560, className }: Props) {
  const [doc, setDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null)
  const [pages, setPages] = useState(0)
  const [cur, setCur] = useState(page)
  const [scale, setScale] = useState(1)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const renderTask = useRef<any>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    fetchBuffer(src)
      .then((buf) => pdfjsLib.getDocument({ data: new Uint8Array(buf), cMapUrl: '/cmaps/', cMapPacked: true, standardFontDataUrl: '/standard_fonts/' }).promise)
      .then((d) => {
        if (cancelled) return
        setDoc(d)
        setPages(d.numPages)
        setLoading(false)
        onLoaded?.({ pages: d.numPages })
      })
      .catch((e) => {
        if (cancelled) return
        setError(String(e?.message || e))
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [src])

  useEffect(() => {
    setCur(Math.min(Math.max(1, page), pages || 1))
  }, [page, pages])

  // 单页渲染
  useEffect(() => {
    if (mode !== 'single' || !doc || !canvasRef.current) return
    let cancelled = false
    renderTask.current?.cancel?.()
    doc.getPage(cur).then((p) => {
      if (cancelled || !canvasRef.current) return
      const base = p.getViewport({ scale: 1 })
      const s = (width / base.width) * scale
      const vp = p.getViewport({ scale: s * (window.devicePixelRatio || 1) })
      const canvas = canvasRef.current
      canvas.width = Math.floor(vp.width)
      canvas.height = Math.floor(vp.height)
      canvas.style.width = `${Math.floor(vp.width / (window.devicePixelRatio || 1))}px`
      canvas.style.height = `${Math.floor(vp.height / (window.devicePixelRatio || 1))}px`
      const ctx = canvas.getContext('2d')!
      renderTask.current = p.render({ canvasContext: ctx, viewport: vp })
      renderTask.current.promise.catch(() => {})
    })
    return () => {
      cancelled = true
      renderTask.current?.cancel?.()
    }
  }, [doc, cur, scale, mode, width])

  // 连续渲染
  useEffect(() => {
    if (mode !== 'scroll' || !doc || !scrollRef.current) return
    let cancelled = false
    const host = scrollRef.current
    host.innerHTML = ''
    const dpr = window.devicePixelRatio || 1
    const draw = async () => {
      for (let i = 1; i <= doc.numPages; i++) {
        if (cancelled) return
        const p = await doc.getPage(i)
        const base = p.getViewport({ scale: 1 })
        const vp = p.getViewport({ scale: (width / base.width) * scale * dpr })
        const wrap = document.createElement('div')
        wrap.style.cssText = 'display:flex;flex-direction:column;align-items:center;gap:6px;margin-bottom:14px'
        const canvas = document.createElement('canvas')
        canvas.className = 'pdf-page'
        canvas.width = Math.floor(vp.width)
        canvas.height = Math.floor(vp.height)
        canvas.style.width = `${Math.floor(vp.width / dpr)}px`
        canvas.style.height = `${Math.floor(vp.height / dpr)}px`
        const cap = document.createElement('div')
        cap.className = 'small dim'
        cap.textContent = `第 ${i} 页 / 共 ${doc.numPages} 页`
        wrap.appendChild(canvas)
        wrap.appendChild(cap)
        host.appendChild(wrap)
        const ctx = canvas.getContext('2d')!
        await p.render({ canvasContext: ctx, viewport: vp }).promise.catch(() => {})
      }
    }
    draw()
    return () => {
      cancelled = true
    }
  }, [doc, scale, mode, width])

  if (error) return <div className="callout err">PDF 载入失败：{error}</div>
  return (
    <div className={cx('pdf-viewer', className)}>
      <div className="pdf-toolbar" style={{ width: '100%' }}>
        {mode === 'single' && (
          <>
            <button className="btn icon sm" disabled={cur <= 1} onClick={() => { const n = cur - 1; setCur(n); onPageChange?.(n) }} aria-label="上一页">
              <ChevronLeft size={14} />
            </button>
            <span>
              第 <b>{cur}</b> / {pages || '—'} 页
            </span>
            <button className="btn icon sm" disabled={cur >= pages} onClick={() => { const n = cur + 1; setCur(n); onPageChange?.(n) }} aria-label="下一页">
              <ChevronRight size={14} />
            </button>
          </>
        )}
        <span className="grow" />
        <button className="btn icon sm" onClick={() => setScale((s) => Math.max(0.6, +(s - 0.15).toFixed(2)))} aria-label="缩小">
          <ZoomOut size={14} />
        </button>
        <span>{Math.round(scale * 100)}%</span>
        <button className="btn icon sm" onClick={() => setScale((s) => Math.min(2.4, +(s + 0.15).toFixed(2)))} aria-label="放大">
          <ZoomIn size={14} />
        </button>
      </div>
      {loading && <div className="small dim">正在载入 PDF…</div>}
      {mode === 'single' ? <canvas ref={canvasRef} className="pdf-page" /> : <div ref={scrollRef} style={{ width: '100%' }} />}
    </div>
  )
}

// ---------------------------------------------------------------- 右侧面板

type PanelState = { title: string; node: React.ReactNode; key: string } | null
const PanelCtx = createContext<{ open: (title: string, node: React.ReactNode, key?: string) => void; close: () => void; panel: PanelState }>({
  open: () => {},
  close: () => {},
  panel: null,
})

export function PanelProvider({ children }: { children: React.ReactNode }) {
  const [panel, setPanel] = useState<PanelState>(null)
  const open = useCallback((title: string, node: React.ReactNode, key = String(Date.now())) => setPanel({ title, node, key }), [])
  const close = useCallback(() => setPanel(null), [])
  return <PanelCtx.Provider value={{ open, close, panel }}>{children}</PanelCtx.Provider>
}

export function usePanel() {
  return useContext(PanelCtx)
}

export function RightPanel() {
  const { panel, close } = usePanel()
  if (!panel) return null
  return (
    <aside className="right-panel" aria-label="详情面板">
      {panel.key.startsWith('notice-') ? <ResizeHandle key="notice" pane="notice" /> : <ResizeHandle key="detail" pane="detail" />}
      <div className="right-panel-head">
        <div className="right-panel-title" title={panel.title}>
          {panel.title}
        </div>
        <button className="btn icon ghost" onClick={close} aria-label="关闭面板">
          <ChevronRight size={18} />
        </button>
      </div>
      <div className="right-panel-body" key={panel.key}>
        {panel.node}
      </div>
    </aside>
  )
}

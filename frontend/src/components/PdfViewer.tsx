import { ResizeHandle } from './ResizeHandle'
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Maximize2, X, ZoomIn, ZoomOut } from 'lucide-react'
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
export function PdfViewer({ src, mode = 'single', page = 1, onPageChange, onLoaded, className }: Props) {
  const [doc, setDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null)
  const [pages, setPages] = useState(0)
  const [cur, setCur] = useState(page)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const inline = useRef<HTMLDivElement>(null)

  // 两个视图共用一份文件，关闭大窗时侧栏仍在原处。
  useEffect(() => {
    const controller = new AbortController()
    let task: pdfjsLib.PDFDocumentLoadingTask | undefined
    setDoc(null)
    setError('')
    setLoading(true)
    fetchBuffer(src, controller.signal).then(async buf => {
      if (controller.signal.aborted) return
      task = pdfjsLib.getDocument({ data: new Uint8Array(buf), cMapUrl: '/cmaps/', cMapPacked: true, standardFontDataUrl: '/standard_fonts/' })
      const file = await task.promise
      if (controller.signal.aborted) return
      setDoc(file)
      setPages(file.numPages)
      setCur(Math.min(Math.max(1, page), file.numPages))
      setLoading(false)
      onLoaded?.({ pages: file.numPages })
    }).catch(e => {
      if (!controller.signal.aborted) setError(String(e?.message || e))
    })
    return () => {
      controller.abort()
      void task?.destroy()
    }
  }, [src])

  useEffect(() => {
    setCur(Math.min(Math.max(1, page), pages || 1))
  }, [page, pages])

  const change = (n: number) => {
    setCur(n)
    onPageChange?.(n)
  }
  const open = () => {
    // 连续预览从当前可见页进入大窗。
    const host = inline.current
    if (mode === 'scroll' && host) {
      const top = Math.max(0, host.getBoundingClientRect().top) + 12
      const index = Array.from(host.children).findIndex(el => el.getBoundingClientRect().bottom > top)
      if (index >= 0) change(index + 1)
    }
    setExpanded(true)
    dialog.current?.showModal()
  }

  if (error) return <div className="callout err">PDF 载入失败：{error}</div>
  if (loading || !doc) return <div className="small dim">正在载入 PDF…</div>
  const shared = { doc, cur, change }
  return <>
    <PdfSurface key={src} {...shared} continuous={mode === 'scroll'} host={inline}
      className={className} action={open} />
    <dialog ref={dialog} className={expanded ? 'pdf-dialog modal-mask' : 'pdf-dialog'} aria-label="PDF 大窗预览"
      onKeyDown={e => { if (e.key === 'Escape') e.stopPropagation() }}
      onClick={e => { if (e.target === e.currentTarget) dialog.current?.close() }}
      onClose={() => {
        setExpanded(false)
        const host = inline.current
        if (host && mode === 'scroll') {
          const target = host.children[cur - 1]
          if (target) host.scrollTop += target.getBoundingClientRect().top - host.getBoundingClientRect().top
        }
      }}>
      {expanded && <PdfSurface {...shared} large action={() => dialog.current?.close()} />}
    </dialog>
  </>
}

type SurfaceProps = {
  doc: pdfjsLib.PDFDocumentProxy
  cur: number
  change: (n: number) => void
  continuous?: boolean
  large?: boolean
  className?: string
  host?: React.RefObject<HTMLDivElement>
  action: () => void
}

function PdfSurface({ doc, cur, change, continuous, large, className, host, action }: SurfaceProps) {
  const local = useRef<HTMLDivElement>(null)
  const viewport = host || local
  const [fit, setFit] = useState(0)
  const [zoom, setZoom] = useState(100)
  // 以滚动区的实际宽度为基准，给滚动条和纸张阴影留出空间。
  useEffect(() => {
    const el = viewport.current!
    const observer = new ResizeObserver(() => setFit(Math.max(1, el.clientWidth - 16)))
    observer.observe(el)
    return () => observer.disconnect()
  }, [viewport])
  useEffect(() => {
    if (!continuous) viewport.current?.scrollTo(0, 0)
  }, [cur, continuous, viewport])
  const adjust = (next: number) => {
    const el = viewport.current!
    const ratio = next / zoom
    const x = (el.scrollLeft + el.clientWidth / 2) * ratio - el.clientWidth / 2
    const y = el.scrollTop * ratio
    setZoom(next)
    requestAnimationFrame(() => el.scrollTo(x, y))
  }
  const size = Math.round(fit * zoom / 100)
  return <div className={cx('pdf-viewer', className)}>
    <div className="pdf-toolbar">
      {!continuous && <>
        <button type="button" className="btn icon sm" disabled={cur <= 1} onClick={() => change(cur - 1)} aria-label="上一页"><ChevronLeft size={15}/></button>
        <span>{cur} / {doc.numPages}</span>
        <button type="button" className="btn icon sm" disabled={cur >= doc.numPages} onClick={() => change(cur + 1)} aria-label="下一页"><ChevronRight size={15}/></button>
      </>}
      <span className="grow"/>
      <button type="button" className="btn icon sm" disabled={zoom <= 50} onClick={() => adjust(zoom - 25)} aria-label="缩小"><ZoomOut size={15}/></button>
      <button type="button" className="btn sm pdf-percent" title="适应宽度" onClick={() => adjust(100)}>{zoom}%</button>
      <button type="button" className="btn icon sm" disabled={zoom >= 300} onClick={() => adjust(zoom + 25)} aria-label="放大"><ZoomIn size={15}/></button>
      <button type="button" className="btn sm" onClick={action}>{large ? <><X size={14}/>关闭</> : <><Maximize2 size={14}/>大窗</>}</button>
    </div>
    <div className="pdf-viewport" ref={viewport}>
      {size > 0 && (continuous
        ? Array.from({ length: doc.numPages }, (_, i) => <PdfSheet key={i} doc={doc} number={i+1} size={size} caption/>)
        : <PdfSheet key={cur} doc={doc} number={cur} size={size}/>)}
    </div>
  </div>
}

// 只绘制视口附近的纸张，连续预览放大时也不用为整份文件分配高清画布。
function PdfSheet({ doc, number, size, caption }: { doc: pdfjsLib.PDFDocumentProxy; number: number; size: number; caption?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(!caption)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!caption) return
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: '400px' })
    observer.observe(canvas.current!)
    return () => observer.disconnect()
  }, [caption])

  useEffect(() => {
    const el = canvas.current!
    let cancelled = false
    let task: pdfjsLib.RenderTask | undefined
    doc.getPage(number).then(async page => {
      if (cancelled) return
      const base = page.getViewport({ scale: 1 })
      el.style.aspectRatio = base.width + ' / ' + base.height
      if (!visible) {
        el.width = el.height = 1
        return
      }
      // 显示尺寸只设宽度。内部像素按屏幕密度重绘，限制单页的内存占用。
      const pixels = Math.min(size * window.devicePixelRatio, 4096, Math.sqrt(16000000 * base.width / base.height))
      const vp = page.getViewport({ scale: pixels / base.width })
      el.width = Math.round(vp.width)
      el.height = Math.round(vp.height)
      task = page.render({ canvasContext: el.getContext('2d')!, viewport: vp })
      await task.promise
    }).catch(e => {
      if (!cancelled) setError(String(e?.message || e))
    })
    return () => { cancelled = true; task?.cancel() }
  }, [doc, number, size, visible])
  return <div className="pdf-sheet" style={{ width: size }}>
    {error && <div className="callout err">第 {number} 页显示失败，{error}</div>}
    <canvas ref={canvas} className="pdf-page" aria-label={'第 ' + number + ' 页'}/>
    {caption && <div className="small dim">第 {number} 页 / 共 {doc.numPages} 页</div>}
  </div>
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

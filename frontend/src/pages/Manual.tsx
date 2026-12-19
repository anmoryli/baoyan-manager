import { ResizeHandle } from '../components/ResizeHandle'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, BookOpen, Search } from 'lucide-react'
import { api, ApiError, fileUrl } from '../lib/api'
import { cx } from '../lib/format'
import { Callout, Empty, Loading } from '../components/ui'

type Section = { id: string; title: string; html: string }
type ManualDoc = { title?: string; updated_at?: string; intro?: string; sections?: Section[] }

type SectionView = Section & { text: string }

function plainText(html: string): string {
  try {
    const doc = new DOMParser().parseFromString(html || '', 'text/html')
    return (doc.body.textContent || '').replace(/\s+/g, ' ').trim()
  } catch {
    return (html || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
  }
}

/** 手册里的图片由后端 /api/manual/<file> 提供，需要带上本机令牌。 */
function withToken(html: string): string {
  return (html || '').replace(/src=(["'])(\/api\/manual\/[^"']+)\1/g, (_m, _q, p: string) => `src="${fileUrl(p)}"`)
}

function escapeHtml(s: string): string {
  return String(s || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string))
}

const hasHeading = (html: string) => /^\s*<h[1-3][\s>]/i.test(html || '')

export default function Manual() {
  const [doc, setDoc] = useState<ManualDoc | null>(null)
  const [loading, setLoading] = useState(true)
  const [missing, setMissing] = useState(false)
  const [failed, setFailed] = useState('')
  const [q, setQ] = useState('')
  const [active, setActive] = useState('')
  const [lightbox, setLightbox] = useState<string | null>(null)

  const bodyRef = useRef<HTMLDivElement>(null)
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({})

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await api<ManualDoc>('/api/manual/manual.json')
      setDoc(r)
      setMissing(false)
      setFailed('')
    } catch (e: any) {
      setDoc(null)
      if (e instanceof ApiError && e.status === 404) setMissing(true)
      else setFailed(e?.message || '读取手册失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const sections: SectionView[] = useMemo(
    () =>
      (doc?.sections || []).map((s) => ({
        id: s.id,
        title: s.title,
        html: withToken(s.html),
        text: plainText(s.html),
      })),
    [doc],
  )

  const visible = useMemo(() => {
    const key = q.trim().toLowerCase()
    if (!key) return sections
    return sections.filter((s) => `${s.title} ${s.text}`.toLowerCase().includes(key))
  }, [sections, q])

  // 滚动时高亮当前章节
  useEffect(() => {
    const body = bodyRef.current
    if (!body || visible.length === 0) return
    let scroller: HTMLElement | null = null
    let node: HTMLElement | null = body.parentElement
    while (node) {
      const oy = getComputedStyle(node).overflowY
      if (oy === 'auto' || oy === 'scroll') {
        scroller = node
        break
      }
      node = node.parentElement
    }
    const update = () => {
      const top = scroller ? scroller.getBoundingClientRect().top : 0
      let current = visible[0].id
      for (const s of visible) {
        const el = sectionRefs.current[s.id]
        if (el && el.getBoundingClientRect().top - top <= 120) current = s.id
      }
      setActive(current)
    }
    update()
    const target: EventTarget = scroller || window
    target.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    return () => {
      target.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
    }
  }, [visible])

  // 让手册里的图片可点击放大
  useEffect(() => {
    const el = bodyRef.current
    if (!el) return
    el.querySelectorAll('img').forEach((img) => {
      img.classList.add('zoomable')
      img.setAttribute('loading', 'lazy')
      if (!img.getAttribute('alt')) img.setAttribute('alt', '手册截图')
    })
  }, [visible])

  // Esc 关闭大图
  useEffect(() => {
    if (!lightbox) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightbox(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [lightbox])

  const onBodyClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement
    if (t && t.tagName === 'IMG') {
      const src = (t as HTMLImageElement).getAttribute('src')
      if (src) setLightbox(src)
    }
  }

  const jump = (id: string) => {
    setActive(id)
    sectionRefs.current[id]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  if (loading) return <Loading large text="正在读取使用手册…" />

  if (missing) {
    return (
      <div className="main-inner">
        <div className="page-head">
          <div className="grow">
            <h1>使用手册</h1>
            <div className="page-desc">从建立档案到确认待录取的操作说明。</div>
          </div>
        </div>
        <Empty
          title="手册尚未生成"
          desc="手册会逐步讲解：建立个人档案、导入材料、浏览通知与创建申请、生成并导出申请材料、保研日程与邮件提醒、AI 定位与问答，以及数据备份与隐私设置。生成后会随程序一起打包。"
          action={
            <button className="btn" onClick={load}>
              重新读取
            </button>
          }
        />
      </div>
    )
  }

  if (failed || !doc) {
    return (
      <div className="main-inner">
        <div className="page-head">
          <div className="grow">
            <h1>使用手册</h1>
          </div>
        </div>
        <Callout tone="err" icon={<AlertTriangle size={16} />} action={<button className="btn sm" onClick={load}>重新读取</button>}>
          {failed || '读取手册失败'}
        </Callout>
      </div>
    )
  }

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>{doc.title || '使用手册'}</h1>
          <div className="page-desc">
            <BookOpen size={13} style={{ verticalAlign: -2, marginRight: 4 }} />
            {doc.updated_at ? `更新于 ${doc.updated_at}` : '随程序一起打包的离线手册'}
          </div>
        </div>
        <div className="page-actions">
          <Search size={14} className="dim" />
          <input
            className="input"
            style={{ width: 220 }}
            value={q}
            placeholder="在手册中搜索"
            onChange={(e) => setQ(e.target.value)}
            aria-label="在手册中搜索"
          />
          {q && (
            <button className="btn sm ghost" onClick={() => setQ('')}>
              清空
            </button>
          )}
        </div>
      </div>

      {visible.length === 0 ? (
        <Empty title="没有找到相关内容" desc="换个关键词试试，例如 备份、提醒、导出。" action={<button className="btn sm" onClick={() => setQ('')}>显示全部章节</button>} />
      ) : (
        <div className="manual resizable-grid">
        <ResizeHandle pane="manual" />
          <nav className="manual-toc" aria-label="手册目录">
            {q.trim() && <div className="small dim" style={{ padding: '4px 10px' }}>匹配 {visible.length} 个章节</div>}
            {visible.map((s) => (
              <a
                key={s.id}
                href={`#${s.id}`}
                className={cx(active === s.id && 'active')}
                onClick={(e) => {
                  e.preventDefault()
                  jump(s.id)
                }}
              >
                {s.title}
              </a>
            ))}
          </nav>

          <div className="manual-body" ref={bodyRef} onClick={onBodyClick}>
            {doc.intro && <p className="muted">{doc.intro}</p>}
            {visible.map((s) => (
              <section
                key={s.id}
                id={s.id}
                ref={(el) => {
                  sectionRefs.current[s.id] = el
                }}
                dangerouslySetInnerHTML={{ __html: (hasHeading(s.html) ? '' : `<h2>${escapeHtml(s.title)}</h2>`) + s.html }}
              />
            ))}
          </div>
        </div>
      )}

      {lightbox && (
        <div className="lightbox" onClick={() => setLightbox(null)} role="dialog" aria-modal="true" aria-label="查看大图">
          <img src={lightbox} alt="手册截图大图" />
        </div>
      )}
    </div>
  )
}

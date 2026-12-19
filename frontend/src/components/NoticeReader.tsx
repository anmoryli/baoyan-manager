import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ExternalLink, Minus, Plus, RefreshCw } from 'lucide-react'
import { openExternal } from '../lib/bridge'

type Source = { url: string; title: string; raw_text?: string; is_aggregator?: boolean | number }

// 直接显示发布页。资料整理和离线摘录单独标识，不混进学校原文。
export function NoticeReader({ notice, children }: { notice: Source; children: React.ReactNode }) {
  const [original, setOriginal] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const [scale, setScale] = useState(85)
  const [loaded, setLoaded] = useState('')
  const [error, setError] = useState(false)
  const slot = useRef<HTMLDivElement>(null)
  const reader = window.byq?.reader
  const url = /^https?:\/\//i.test(notice.url) ? notice.url : ''
  const cache = notice.raw_text?.trim()
  const retry = () => { setLoaded(''); setError(false); setAttempt(a => a + 1) }

  useEffect(() => {
    if (!original || !reader || !url) return
    const id = crypto.randomUUID()
    let alive = true
    const timer = window.setTimeout(() => {
      reader.close(id)
      setError(true)
    }, 25000)
    reader.open(id, url).then(address => {
      if (alive && address) setLoaded(id)
    }).catch(() => { if (alive) setError(true) }).finally(() => window.clearTimeout(timer))
    return () => {
      alive = false
      window.clearTimeout(timer)
      reader.close(id)
    }
  }, [reader, url, original, attempt])

  useLayoutEffect(() => {
    const host = slot.current
    if (!reader || !host || !loaded || !original) return
    // 原生网页层在主界面上方。弹窗和拖动期间收起它，防止盖住控件或抢走鼠标。
    const position = () => {
      const { x, y, width, height } = host.getBoundingClientRect()
      const covered = document.querySelector('.modal-mask,.lightbox,body.resizing')
      reader.layout(loaded, covered ? null : { x, y, width, height, zoom: scale / 100 })
    }
    const resize = new ResizeObserver(position)
    resize.observe(host)
    const overlays = new MutationObserver(position)
    overlays.observe(document.body, { attributes: true, attributeFilter: ['class'], childList: true, subtree: true })
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    position()
    return () => {
      resize.disconnect()
      overlays.disconnect()
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
      reader.layout(loaded, null)
    }
  }, [reader, loaded, original, scale])

  return <section className="notice-reader">
    <div className="reader-bar">
      <div className="seg">
        <button className={original ? 'active' : ''} onClick={() => setOriginal(true)}>{notice.is_aggregator ? '来源网页' : '学校原文'}</button>
        <button className={!original ? 'active' : ''} onClick={() => { setLoaded(''); setError(false); setOriginal(false) }}>整理信息</button>
      </div>
      {original && reader && <div className="reader-zoom">
        <button aria-label="缩小原文" disabled={scale <= 35} onClick={() => setScale(scale - 10)}><Minus size={14}/></button>
        <button title="恢复默认缩放" onClick={() => setScale(85)}>{scale}%</button>
        <button aria-label="放大原文" disabled={scale >= 155} onClick={() => setScale(scale + 10)}><Plus size={14}/></button>
      </div>}
      <button className="btn sm" disabled={!url} onClick={() => openExternal(url)}><ExternalLink size={14}/>浏览器打开</button>
    </div>
    {!original ? <div className="reader-summary">{children}</div> :
      <>
        <div className="reader-source"><strong>{notice.title}</strong><span className="small dim truncate" title={url}>{url}</span></div>
        {error || !url ? <div className="reader-summary">
          <p>原文网页暂时无法打开。</p>
          {url && <button className="btn sm" onClick={retry}><RefreshCw size={13}/>重试</button>}
          {cache && cache !== notice.title.trim() && <><h3>本地文字摘录</h3><div className="reader-cache">{cache}</div></>}
        </div> : reader ? <div ref={slot} className="reader-slot">{!loaded && '正在加载原文…'}</div>
          : <iframe key={attempt} className="reader-slot" sandbox="" referrerPolicy="no-referrer" src={url} title="通知原文" />}
      </>}
  </section>
}

import React, { createContext, useContext, useMemo, useState } from 'react'
import type { GlossaryItem } from '../lib/types'

const GlossaryCtx = createContext<GlossaryItem[]>([])

export function GlossaryProvider({ items, children }: { items: GlossaryItem[]; children: React.ReactNode }) {
  return <GlossaryCtx.Provider value={items}>{children}</GlossaryCtx.Provider>
}

export function useGlossary() {
  return useContext(GlossaryCtx)
}

/** 术语就地解释：悬停或聚焦时显示简短解释。 */
export function Term({ children }: { children: string }) {
  const items = useGlossary()
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null)
  const item = items.find((g) => g.term === children)
  if (!item) return <>{children}</>
  const show = (e: React.MouseEvent | React.FocusEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    const x = Math.min(r.left, window.innerWidth - 320)
    const below = r.bottom + 8
    const y = below + 110 > window.innerHeight ? r.top - 8 - 100 : below
    setPos({ x: Math.max(8, x), y })
  }
  return (
    <>
      <span className="term" tabIndex={0} onMouseEnter={show} onMouseLeave={() => setPos(null)} onFocus={show} onBlur={() => setPos(null)}>
        {children}
      </span>
      {pos && (
        <div className="term-pop" style={{ left: pos.x, top: pos.y }} role="tooltip">
          <b>
            {item.term} · {item.short}
          </b>
          {item.detail}
        </div>
      )}
    </>
  )
}

/** 把一段文字里出现的术语自动变成可解释的词。 */
export function RichText({ text }: { text: string }) {
  const items = useGlossary()
  const parts = useMemo(() => {
    if (!items.length || !text) return [text]
    const terms = [...items].sort((a, b) => b.term.length - a.term.length)
    const pattern = new RegExp(`(${terms.map((t) => t.term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'g')
    return text.split(pattern)
  }, [items, text])
  return (
    <>
      {parts.map((p, i) => (
        <React.Fragment key={i}>{items.some((g) => g.term === p) ? <Term>{p}</Term> : p}</React.Fragment>
      ))}
    </>
  )
}

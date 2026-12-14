import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { cx } from '../lib/format'

// ---------------------------------------------------------------- Toast

type Toast = { id: number; text: string; tone?: 'ok' | 'err' | '' }
const ToastCtx = createContext<{ push: (text: string, tone?: Toast['tone']) => void }>({ push: () => {} })

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const push = useCallback((text: string, tone: Toast['tone'] = '') => {
    const id = Date.now() + Math.random()
    setItems((s) => [...s, { id, text, tone }])
    setTimeout(() => setItems((s) => s.filter((t) => t.id !== id)), tone === 'err' ? 5200 : 3200)
  }, [])
  return (
    <ToastCtx.Provider value={{ push }}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={cx('toast', t.tone)}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function useToast() {
  return useContext(ToastCtx)
}

// ---------------------------------------------------------------- 基础组件

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  wide,
}: {
  open: boolean
  title: string
  onClose: () => void
  children: React.ReactNode
  footer?: React.ReactNode
  wide?: boolean
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="modal-mask" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={cx('modal', wide && 'wide')} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="btn icon ghost" onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

export function Callout({ tone = 'info', icon, children, action }: { tone?: string; icon?: React.ReactNode; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className={cx('callout', tone)}>
      {icon && <span style={{ marginTop: 2 }}>{icon}</span>}
      <div className="grow">
        {children}
        {action && <div>{action}</div>}
      </div>
    </div>
  )
}

export function Empty({ title, desc, action }: { title: string; desc?: string; action?: React.ReactNode }) {
  return (
    <div className="empty">
      <div className="title">{title}</div>
      {desc && <div className="small">{desc}</div>}
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  )
}

export function Loading({ text = '加载中…', large }: { text?: string; large?: boolean }) {
  return (
    <div style={{ padding: large ? 48 : 18, textAlign: 'center', color: 'var(--text-3)' }}>
      <span className={cx('spinner', large && 'lg')} /> <span style={{ marginLeft: 8 }}>{text}</span>
    </div>
  )
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} className={cx('switch', checked && 'on')} onClick={() => onChange(!checked)} />
  )
}

export function Field({ label, hint, children, full }: { label: React.ReactNode; hint?: string; children: React.ReactNode; full?: boolean }) {
  return (
    <div className={cx('field', full && 'full')}>
      <label>{label}</label>
      {children}
      {hint && <div className="small dim">{hint}</div>}
    </div>
  )
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { key: T; label: string; icon?: React.ReactNode; count?: number }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={cx('tab', value === t.key && 'active')} onClick={() => onChange(t.key)}>
          {t.icon}
          {t.label}
          {t.count !== undefined && t.count > 0 && <span className="badge-count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Segmented<T extends string>({ options, value, onChange }: { options: { key: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={o.key} className={cx(value === o.key && 'active')} onClick={() => onChange(o.key)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Tag({ tone, children, outline }: { tone?: string; children: React.ReactNode; outline?: boolean }) {
  return <span className={cx('tag', tone, outline && 'outline')}>{children}</span>
}

export function Confirm({ open, title, message, confirmText = '确定', danger, onConfirm, onCancel }: { open: boolean; title: string; message: React.ReactNode; confirmText?: string; danger?: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <Modal
      open={open}
      title={title}
      onClose={onCancel}
      footer={
        <>
          <button className="btn" onClick={onCancel}>
            取消
          </button>
          <button className={cx('btn', danger ? 'danger' : 'primary')} onClick={onConfirm}>
            {confirmText}
          </button>
        </>
      }
    >
      <div className="muted">{message}</div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 错误边界

export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  render() {
    if (this.state.error) {
      return (
        <div className="callout err" style={{ margin: 24 }}>
          <div className="grow">
            <b>界面出现错误</b>
            <div className="small pre-wrap">{String(this.state.error?.message || this.state.error)}</div>
            <button className="btn sm" style={{ marginTop: 8 }} onClick={() => location.reload()}>
              重新载入
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

// ---------------------------------------------------------------- 简易下拉菜单

export function Menu({ label, children, align = 'right' }: { label: React.ReactNode; children: (close: () => void) => React.ReactNode; align?: 'left' | 'right' }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    if (open) document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])
  return (
    <div ref={ref} style={{ position: 'relative', display: 'inline-block' }}>
      <span onClick={() => setOpen((o) => !o)}>{label}</span>
      {open && (
        <div
          style={{
            position: 'absolute',
            top: '100%',
            [align]: 0,
            marginTop: 4,
            background: 'var(--surface)',
            border: '1px solid var(--border)',
            borderRadius: 8,
            boxShadow: 'var(--shadow-lg)',
            padding: 4,
            minWidth: 150,
            zIndex: 60,
          }}
          onClick={() => setOpen(false)}
        >
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  )
}

export function MenuItem({ children, onClick, danger }: { children: React.ReactNode; onClick: () => void; danger?: boolean }) {
  return (
    <button
      className="nav-item"
      style={{ padding: '6px 10px', fontSize: 13, color: danger ? 'var(--err)' : undefined }}
      onClick={(e) => {
        e.stopPropagation()
        onClick()
      }}
    >
      {children}
    </button>
  )
}

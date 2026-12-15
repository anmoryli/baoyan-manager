import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AlertTriangle, BookOpen, Cpu, Info, KeyRound, RefreshCw, Search, ShieldCheck, User } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import { appInfo, hasShell } from '../lib/bridge'
import type { GlossaryItem } from '../lib/types'
import { fmtSize } from '../lib/format'
import { Callout, Empty, Field, Loading, Segmented, Tag, useToast } from '../components/ui'

type SystemInfo = {
  name: string
  version: string
  api_version: string
  build: { exe_size?: number; exe_sha256?: string; built_at?: string; tested_env?: string }
  data_dir: string
  db_size: number
  materials_size: number
  python: string
  platform: string
  machine: string
  cpu_count?: number
  frozen?: boolean
  known_limitations: string[]
  sync_enabled?: boolean
}

type CloseMode = 'ask' | 'tray' | 'quit'

const CLOSE_OPTIONS: { key: CloseMode; label: string }[] = [
  { key: 'ask', label: '询问' },
  { key: 'tray', label: '最小化到托盘' },
  { key: 'quit', label: '完全退出' },
]

export default function About() {
  const nav = useNavigate()
  const { push: notify } = useToast()
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState('')
  const [glossary, setGlossary] = useState<GlossaryItem[]>([])
  const [glossaryLoading, setGlossaryLoading] = useState(true)
  const [q, setQ] = useState('')


  const [closeMode, setCloseMode] = useState<CloseMode | null>(null)
  const [traySupported, setTraySupported] = useState(true)

  const loadInfo = useCallback(async () => {
    try {
      const r = await api<SystemInfo>('/api/system/info')
      setInfo(r)
      setFailed('')
    } catch (e: any) {
      setFailed(e?.message || '读取系统信息失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadInfo()
    api<{ items: GlossaryItem[] }>('/api/glossary')
      .then((r) => setGlossary(r.items || []))
      .catch(() => setGlossary([]))
      .finally(() => setGlossaryLoading(false))
  }, [loadInfo])

  useEffect(() => {
    let cancelled = false
    appInfo().then((i) => {
      if (cancelled) return
      const mode = i?.closeBehavior
      if (mode === 'ask' || mode === 'tray' || mode === 'quit') setCloseMode(mode)
      setTraySupported(!!i?.tray)
    })
    return () => {
      cancelled = true
    }
  }, [])

  const changeClose = async (mode: CloseMode) => {
    setCloseMode(mode)
    try {
      // 桥接声明里只写了 tray / quit；询问模式同样交给外壳处理
      await window.byq?.setCloseBehavior?.(mode as 'tray' | 'quit', true)
      notify('关闭行为已保存', 'ok')
    } catch (e: any) {
      notify(e?.message || '设置失败', 'err')
    }
  }

  const terms = useMemo(() => {
    const key = q.trim().toLowerCase()
    if (!key) return glossary
    return glossary.filter((g) => `${g.term} ${g.short} ${g.detail}`.toLowerCase().includes(key))
  }, [glossary, q])


  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>关于与帮助</h1>
          <div className="page-desc">查看版本、常用术语和窗口关闭方式。</div>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={loadInfo}>
            <RefreshCw size={14} /> 刷新
          </button>
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          <Info size={15} /> 版本信息
        </div>
        {loading ? (
          <Loading text="正在读取系统信息…" />
        ) : failed || !info ? (
          <Callout tone="err" icon={<AlertTriangle size={16} />} action={<button className="btn sm" onClick={loadInfo}>重新读取</button>}>
            {failed || '读取失败'}
          </Callout>
        ) : (
          <div className="kv">
            <dt>名称</dt>
            <dd>{info.name}</dd>
            <dt>版本</dt>
            <dd>
              {info.version}
            </dd>
            <dt>数据目录</dt>
            <dd className="mono small" style={{ wordBreak: 'break-all' }}>
              {info.data_dir}
            </dd>
            <dt>数据库大小</dt>
            <dd>{fmtSize(info.db_size)}</dd>
            <dt>材料占用</dt>
            <dd>{fmtSize(info.materials_size)}</dd>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-title">已知限制</div>
        {info?.known_limitations?.length ? (
          <ul className="stack" style={{ margin: 0, paddingLeft: 18, gap: 6 }}>
            {info.known_limitations.map((t) => (
              <li key={t} className="muted">
                {t}
              </li>
            ))}
          </ul>
        ) : (
          <div className="small dim">暂无记录。</div>
        )}
      </div>

      <div className="card">
        <div className="card-title">
          <span className="grow">术语表</span>
          <span className="small dim">{terms.length} 条</span>
        </div>
        <div className="filter-bar">
          <Search size={14} className="dim" />
          <input className="input" value={q} placeholder="搜索术语，例如 夏令营、预推免、待录取" onChange={(e) => setQ(e.target.value)} />
          {q && (
            <button className="btn sm ghost" onClick={() => setQ('')}>
              清空
            </button>
          )}
        </div>
        {glossaryLoading ? (
          <Loading text="正在读取术语表…" />
        ) : terms.length === 0 ? (
          <Empty title="没有匹配的术语" desc="换个关键词试试。" />
        ) : (
          <div className="stack">
            {terms.map((g) => (
              <div key={g.term} className="item-row" style={{ alignItems: 'flex-start' }}>
                <div className="grow">
                  <div className="list-title">
                    {g.term} <span className="tag">{g.short}</span>
                  </div>
                  <div className="small muted" style={{ marginTop: 4 }}>
                    {g.detail}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-title">快捷入口</div>
        <div className="row wrap">
          <button className="btn" onClick={() => nav('/manual')}>
            <BookOpen size={14} /> 使用手册
          </button>
          <button className="btn" onClick={() => nav('/privacy')}>
            <ShieldCheck size={14} /> 数据与隐私
          </button>
          <button className="btn" onClick={() => nav('/profile')}>
            <User size={14} /> 个人档案
          </button>
        </div>
      </div>

      <div className="card">
        <div className="card-title">关闭行为</div>
        {closeMode && hasShell ? (
          <>
            <div className="row wrap">
              <span className="muted">关闭窗口时：</span>
              <Segmented options={CLOSE_OPTIONS} value={closeMode} onChange={(v) => changeClose(v)} />
            </div>
            <div className="small dim" style={{ marginTop: 8 }}>
              最小化到托盘后，提醒服务继续运行；完全退出后，错过的提醒会在下次启动时列在“日程 → 邮件提醒”里。
              {!traySupported && ' 当前系统不支持托盘，“最小化到托盘”可能不起作用。'}
            </div>
          </>
        ) : (
          <div className="small dim">
            {hasShell ? '桌面外壳没有提供关闭行为设置。' : '当前不是桌面运行环境，关闭窗口时的行为由系统决定。'}
          </div>
        )}
      </div>
    </div>
  )
}

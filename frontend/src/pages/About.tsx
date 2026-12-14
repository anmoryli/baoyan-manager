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
  const { ai, refreshAi } = useApp()
  const { push: notify } = useToast()
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState('')
  const [glossary, setGlossary] = useState<GlossaryItem[]>([])
  const [glossaryLoading, setGlossaryLoading] = useState(true)
  const [q, setQ] = useState('')

  const [aiForm, setAiForm] = useState({ base_url: '', api_key: '', model: '' })
  const [aiReady, setAiReady] = useState(false)
  const [savingAi, setSavingAi] = useState(false)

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

  // AI 配置表单只在首次读到状态时填充，避免轮询覆盖用户输入
  useEffect(() => {
    if (aiReady) return
    if (!ai) return
    setAiForm((f) => ({ ...f, base_url: ai.base_url || '', model: ai.model || '' }))
    setAiReady(true)
  }, [ai, aiReady])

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

  const saveAi = async () => {
    setSavingAi(true)
    try {
      const body: Record<string, string> = { base_url: aiForm.base_url.trim(), model: aiForm.model.trim() }
      if (aiForm.api_key.trim()) body.api_key = aiForm.api_key.trim()
      await api('/api/ai/config', { method: 'PUT', body })
      setAiForm((f) => ({ ...f, api_key: '' }))
      await refreshAi()
      notify('AI 接口设置已保存', 'ok')
    } catch (e: any) {
      notify(e?.message || '保存失败', 'err')
    } finally {
      setSavingAi(false)
    }
  }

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

  const build = info?.build || {}
  const hasBuild = !!(build.exe_sha256 || build.built_at || build.exe_size || build.tested_env)

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>关于与帮助</h1>
          <div className="page-desc">版本信息、AI 接口、已知限制和术语解释都在这里。</div>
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
              {info.version} <span className="dim">· 接口版本 {info.api_version}</span>
            </dd>
            <dt>构建信息</dt>
            <dd>
              {hasBuild ? (
                <div className="stack" style={{ gap: 2 }}>
                  {build.built_at && <div>构建时间：{build.built_at}</div>}
                  {build.exe_size !== undefined && <div>包体大小：约 {Math.floor(build.exe_size / 1048576)} MB（单文件 EXE）</div>}
                  {build.exe_sha256 && (
                    <div className="small mono dim" style={{ wordBreak: 'break-all' }}>
                      SHA-256：{build.exe_sha256}
                    </div>
                  )}
                  {build.tested_env && <div>测试环境：{build.tested_env}</div>}
                </div>
              ) : (
                <span className="dim">开发模式下不提供构建信息</span>
              )}
            </dd>
            <dt>数据目录</dt>
            <dd className="mono small" style={{ wordBreak: 'break-all' }}>
              {info.data_dir}
            </dd>
            <dt>数据库大小</dt>
            <dd>{fmtSize(info.db_size)}</dd>
            <dt>材料占用</dt>
            <dd>{fmtSize(info.materials_size)}</dd>
            <dt>运行平台</dt>
            <dd>
              {info.platform}
              {info.machine ? ` · ${info.machine}` : ''}
            </dd>
            <dt>Python 版本</dt>
            <dd>{info.python}</dd>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-title">
          <Cpu size={15} />
          <span className="grow">AI 接口</span>
          {ai.configured ? <Tag tone="ok">已配置</Tag> : <Tag tone="warn">未配置</Tag>}
        </div>
        <p className="small muted" style={{ marginTop: -4 }}>
          未配置时 AI 定位不可用，其余功能不受影响。
        </p>
        <div className="kv" style={{ marginBottom: 14 }}>
          <dt>接口地址</dt>
          <dd className="mono small" style={{ wordBreak: 'break-all' }}>
            {ai.base_url || <span className="dim">未填写</span>}
          </dd>
          <dt>模型</dt>
          <dd>{ai.model || <span className="dim">未填写</span>}</dd>
          <dt>密钥</dt>
          <dd>{ai.api_key_set ? `已保存（${ai.api_key_hint || '已填写'}）` : <span className="dim">未填写</span>}</dd>
        </div>
        <div className="form-grid">
          <Field label="接口地址" hint="OpenAI 兼容的 /v1/chat/completions 基础地址，例如 https://api.example.com/v1">
            <input className="input" value={aiForm.base_url} placeholder="https://" onChange={(e) => setAiForm({ ...aiForm, base_url: e.target.value })} />
          </Field>
          <Field label="模型名">
            <input className="input" value={aiForm.model} placeholder="例如 gpt-4o-mini" onChange={(e) => setAiForm({ ...aiForm, model: e.target.value })} />
          </Field>
          <Field label="密钥" hint={ai.api_key_set ? '已保存密钥，留空表示不修改。' : '密钥只保存在本机。'}>
            <input
              className="input"
              type="password"
              value={aiForm.api_key}
              placeholder={ai.api_key_set ? '已保存' : 'sk-…'}
              onChange={(e) => setAiForm({ ...aiForm, api_key: e.target.value })}
            />
          </Field>
        </div>
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn primary" onClick={saveAi} disabled={savingAi}>
            <KeyRound size={14} /> {savingAi ? '保存中…' : '保存 AI 接口设置'}
          </button>
        </div>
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

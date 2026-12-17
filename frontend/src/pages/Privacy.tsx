import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, FolderDown, HardDrive, RefreshCw, Send, Server, ShieldCheck, Trash2 } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import { hasShell, saveFile } from '../lib/bridge'
import { cx, fmtAgo, fmtDateTime, fmtSize } from '../lib/format'
import { Callout, Confirm, Empty, Field, Loading, Switch, Tag, useToast } from '../components/ui'

type Overview = {
  consents: { profile?: boolean; ai_chat?: boolean }
  config: { email?: string; server_url: string; enroll_key_set: boolean; enrolled: boolean; user_id: string; client_id: string; ca_cert_path: string; allow_insecure: boolean }
  pending: { profile: Record<string, any> | null; applications: any[]; ai_messages: any[] }
  pending_count: number
  ai_stats: { local_only: number; blocked: number; shared: number }
  ai_messages: any[]
  last_sync_at: string
  last_error: string
  delete_requested_at: string
  whitelist: { field: string; desc: string }[]
  never_uploaded: string[]
  logs: any[]
}

type Backup = { path: string; file_name: string; size: number; mtime: number }



const PROFILE_LABELS: Record<string, string> = {
  major: '专业',
  grade_band: '成绩区间',
  english_band: '英语区间',
  region_pref: '地域偏好',
}

const SHARE_STATUS: Record<string, { label: string; tone: string }> = {
  sent: { label: '已同步', tone: 'ok' },
  queued: { label: '待发送', tone: 'info' },
  local_only: { label: '仅本机', tone: 'warn' },
  blocked: { label: '未授权', tone: '' },
  pending: { label: '待处理', tone: '' },
}

const cut = (s: string | undefined | null, n: number) => {
  const t = String(s || '')
  return t.length > n ? `${t.slice(0, n)}…` : t
}

const pad = (n: number) => String(n).padStart(2, '0')
function fmtMtime(sec: number): string {
  const d = new Date(sec * 1000)
  if (isNaN(d.getTime())) return '—'
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function fieldsText(raw: any): string {
  let f: any = raw
  if (typeof raw === 'string') {
    try {
      f = JSON.parse(raw)
    } catch {
      return raw || '—'
    }
  }
  if (!f || typeof f !== 'object') return '—'
  const parts: string[] = []
  if (Array.isArray(f.profile_fields)) parts.push(`档案字段 ${f.profile_fields.length} 项`)
  if (typeof f.applications === 'number') parts.push(`申请 ${f.applications} 条`)
  if (typeof f.ai_messages === 'number') parts.push(`问答 ${f.ai_messages} 条`)
  return parts.length ? parts.join(' · ') : '—'
}

function profileValue(v: any): string {
  if (Array.isArray(v)) return v.length ? v.join('、') : '未填写'
  if (v === null || v === undefined || v === '') return '未填写'
  return String(v)
}

type LoginProps = { config: Overview['config']; reload: () => Promise<void> }

function Activation({ config, reload }: LoginProps) {
  const { push: notify } = useToast()
  const [server, setServer] = useState(config.server_url || 'http://175.24.205.213')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)

  async function activate(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    try {
      await api('/api/privacy/activate', { method: 'POST', body: { server_url: server.trim(), code: code.trim() } })
      setCode('')
      await reload()
      notify('本机激活成功', 'ok')
    } catch (error: any) {
      notify(error.message, 'err')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card">
      <div className="card-title">
        <Server size={15} /><span className="grow">设备激活</span>
        <Tag tone={config.enrolled ? 'ok' : ''}>{config.enrolled ? '已接入' : '未接入'}</Tag>
      </div>
      <p className="small muted">核对服务器地址后，输入管理员提供的一次性激活码。重新激活会更新本机登录凭据，保留现有同步授权。</p>
      {server.trim().startsWith('http://') && (
        <p className="small" style={{ color: 'var(--err)' }}>此地址使用 HTTP，激活码、设备令牌、提问和同步数据以明文传输。请勿发送敏感信息。</p>
      )}
      <form onSubmit={activate} className="grid-2">
        <Field label="服务器地址">
          <input className="input" aria-label="激活服务器地址" type="url" required readOnly={busy || !!config.email}
            value={server} onChange={e => { setServer(e.target.value); setCode('') }} />
        </Field>
        <Field label="一次性激活码">
          <div className="row">
            <input className="input" aria-label="一次性激活码" type="password" autoComplete="off" required readOnly={busy}
              value={code} onChange={e => setCode(e.target.value)} placeholder="输入或粘贴激活码" />
            <button type="submit" className="btn primary" disabled={busy || !code.trim()}>
              {busy ? '正在激活…' : config.enrolled ? '重新激活' : '激活本机'}
            </button>
          </div>
        </Field>
      </form>
      <details style={{ marginTop: 14 }}>
        <summary className="small muted" style={{ cursor: 'pointer' }}>使用邮箱登录</summary>
        <EmailLogin config={config} reload={reload} />
      </details>
    </div>
  )
}

function EmailLogin({ config, reload }: LoginProps) {
  const { push: notify } = useToast()
  const [server, setServer] = useState(config.server_url || '')
  const [email, setEmail] = useState(config.email || '')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState<'send' | 'login' | null>(null)
  const [seconds, setSeconds] = useState(0)
  const codeField = useRef<HTMLInputElement>(null)

  // 按实际时间计算，窗口最小化后再打开也能显示正确的剩余秒数。
  const retryAt = useRef(0)
  const waiting = seconds > 0
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => setSeconds(Math.max(0, Math.ceil((retryAt.current - Date.now()) / 1000))), 1000)
    return () => window.clearInterval(timer)
  }, [waiting])

  async function submit(action: 'send' | 'login') {
    if (busy || (action === 'send' && waiting)) return
    setBusy(action)
    try {
      await api('/api/privacy/email/' + action, {
        method: 'POST', body: { server_url: server.trim(), email: email.trim(), code: action === 'login' ? code : '' },
      })
      setCode('')
      if (action === 'send') {
        retryAt.current = Date.now() + 60000
        setSeconds(60)
        notify('验证码已发送，请查看邮箱', 'ok')
        codeField.current?.focus()
      } else {
        notify('邮箱登录成功', 'ok')
        await reload()
      }
    } catch (e: any) {
      notify(e.message, 'err')
    } finally {
      setBusy(null)
    }
  }

  return (
    <form className="card" onSubmit={(event) => { event.preventDefault(); void submit('login') }}>
      <div className="card-title">
        <Server size={15} /><span className="grow">邮箱登录</span>
        {config.email && <Tag tone="ok">本机已绑定邮箱</Tag>}
      </div>
      <p className="small muted">首次登录自动注册。本机绑定后只能用同一邮箱登录。在其他设备登录后，原设备会下线。登录会保留下方的同步授权设置。</p>
      <div className="grid-2">
        <Field label="服务器地址">
          <input className="input" aria-label="服务器地址" type="url" required placeholder="https://…" value={server}
            readOnly={!!busy || !!config.email} onChange={e => { setServer(e.target.value); setCode('') }} />
        </Field>
        <Field label="邮箱">
          <input className="input" aria-label="邮箱" type="email" autoComplete="email" required placeholder="输入接收验证码的邮箱" value={email}
            readOnly={!!busy || !!config.email} onChange={e => { setEmail(e.target.value); setCode('') }} />
        </Field>
      </div>
      <div className="row wrap" style={{ marginTop: 14 }}>
        <input ref={codeField} className="input" style={{ flex: '1 1 160px' }} aria-label="邮箱验证码" placeholder="6 位验证码"
          inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required readOnly={!!busy}
          value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} />
        <button type="button" className="btn" disabled={!!busy || waiting} onClick={e => {
          // 发码时只校验服务器和邮箱，验证码留到登录时校验。
          const inputs = e.currentTarget.form!.querySelectorAll<HTMLInputElement>('input[type=url],input[type=email]')
          if (Array.from(inputs).every(input => input.reportValidity())) void submit('send')
        }}>
          <Send size={14} />{busy === 'send' ? '发送中…' : waiting ? seconds + ' 秒后重发' : '发送验证码'}
        </button>
        <button type="submit" className="btn primary" disabled={!!busy}>
          {busy === 'login' ? '登录中…' : config.email ? '重新登录' : '登录并绑定本机'}
        </button>
      </div>
    </form>
  )
}

export default function Privacy() {
  const { refreshAll } = useApp()
  const { push: notify } = useToast()
  const [data, setData] = useState<Overview | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState('')


  const [notes, setNotes] = useState<{ profile: string; ai_chat: string }>({ profile: '', ai_chat: '' })
  const [busy, setBusy] = useState<string | null>(null)

  const [backups, setBackups] = useState<Backup[]>([])
  const [backupsLoading, setBackupsLoading] = useState(true)
  const [restorePath, setRestorePath] = useState('')
  const [restoreTarget, setRestoreTarget] = useState<string | null>(null)
  const [confirmClear, setConfirmClear] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const load = useCallback(async () => {
    try {
      const r = await api<Overview>('/api/privacy/overview')
      setData(r)
      setFailed('')
    } catch (e: any) {
      setFailed(e?.message || '读取隐私设置失败')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadBackups = useCallback(async () => {
    setBackupsLoading(true)
    try {
      const r = await api<{ items: Backup[] }>('/api/backups')
      setBackups(r.items || [])
    } catch {
      /* 备份列表读取失败时保持空列表 */
    } finally {
      setBackupsLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    loadBackups()
  }, [load, loadBackups])

  // ---------------------------------------------------------------- 授权

  const setConsent = async (kind: 'profile' | 'ai_chat', granted: boolean) => {
    setBusy(`consent-${kind}`)
    try {
      const r = await api<Overview>('/api/privacy/consents', { method: 'PUT', body: { [kind]: granted } })
      setData(r)
      setNotes((n) => ({
        ...n,
        [kind]: granted ? '已开启授权。符合条件的内容会进入待发队列，上面的“实际待传字段”就是将要上传的确切内容。' : '已关闭授权：该类别尚未发送的记录已从待发队列中移除。',
      }))
      notify(granted ? '已开启授权' : '已关闭授权', 'ok')
    } catch (e: any) {
      notify(e?.message || '设置失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  // ---------------------------------------------------------------- 同步

  const clearQueue = async () => {
    setConfirmClear(false)
    setBusy('clear')
    try {
      const r = await api<{ cleared?: number }>('/api/privacy/queue', { method: 'DELETE' })
      await load()
      notify(`已清除 ${r.cleared ?? 0} 条待发记录`, 'ok')
    } catch (e: any) {
      notify(e?.message || '清除失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const requestDelete = async () => {
    setConfirmDelete(false)
    setBusy('delete')
    try {
      await api('/api/privacy/delete-request', { method: 'POST' })
      await load()
      notify('已向运营后台提交删除申请', 'ok')
    } catch (e: any) {
      await load().catch(() => {})
      notify(e?.message || '提交失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  // ---------------------------------------------------------------- 备份

  const createBackup = async (path?: string) => {
    setBusy('backup')
    try {
      const r = await api<{ path: string; file_name: string; size: number }>('/api/backups', { body: path ? { path } : {} })
      await loadBackups()
      notify(`备份已创建：${r.file_name}（${fmtSize(r.size)}）`, 'ok')
    } catch (e: any) {
      notify(e?.message || '备份失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const backupTo = async () => {
    const p = await saveFile('保研备份.zip')
    if (!p) {
      notify('当前环境没有桌面外壳，无法选择保存位置', 'err')
      return
    }
    await createBackup(p)
  }

  const restore = async () => {
    if (!restoreTarget) return
    const target = restoreTarget
    setRestoreTarget(null)
    setBusy('restore')
    try {
      const r = await api<{ pre_restore_backup?: string }>('/api/backups/restore', { body: { path: target } })
      await Promise.all([load(), loadBackups(), refreshAll()])
      notify(r.pre_restore_backup ? `数据已恢复。恢复前的数据已自动备份到：${r.pre_restore_backup}` : '数据已恢复', 'ok')
    } catch (e: any) {
      notify(e?.message || '恢复失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const restoreFromFile = async () => {
    const p = await window.byq?.chooseFile?.({ title: '选择备份文件', filters: [{ name: '备份文件', extensions: ['zip'] }] })
    if (!p) return
    setRestoreTarget(p)
  }

  const redactionByRun = useMemo(() => {
    const map: Record<string, string> = {}
    for (const m of data?.pending?.ai_messages || []) if (m?.run_id) map[m.run_id] = m.redaction || 'none'
    return map
  }, [data])

  if (loading) return <Loading large text="正在读取数据与隐私设置…" />

  if (failed || !data) {
    return (
      <div className="main-inner">
        <div className="page-head">
          <div className="grow">
            <h1>数据与隐私</h1>
          </div>
        </div>
        <Callout tone="err" icon={<AlertTriangle size={16} />} action={<button className="btn sm" onClick={() => { setLoading(true); load() }}>重新读取</button>}>
          {failed || '读取失败'}
        </Callout>
      </div>
    )
  }

  const consentsOn = !!data.consents.profile || !!data.consents.ai_chat
  const pendingProfile = data.pending?.profile
  const pendingApps = data.pending?.applications || []
  const pendingMsgs = data.pending?.ai_messages || []

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>数据与隐私</h1>
          <div className="page-desc">默认只在本机工作。是否同步、同步哪些字段，由你在这里逐项决定。</div>
        </div>
        <div className="page-actions">
          <button className="btn" onClick={() => { load(); loadBackups() }}>
            <RefreshCw size={14} /> 刷新
          </button>
        </div>
      </div>

      <Activation key={JSON.stringify([data.config.server_url, data.config.email])} config={data.config} reload={load} />

      {/* ---- 用途说明 ---- */}
      <div className="card">
        <div className="card-title">
          <ShieldCheck size={15} /> 同步的数据只用于改进产品
        </div>
        <p style={{ marginBottom: 0 }}>
          同步的数据只用于改进产品：了解哪些专业和院校方向更常被申请、问答功能在哪些环节最有帮助。你不授权，程序就只在本机工作。
        </p>
      </div>

      {/* ---- 授权 ---- */}
      <div className="section-title">授权</div>
      <div className="grid-2">
        <div className="consent-card">
          <div className="grow">
            <div className="list-title">基本档案与申请信息</div>
            <div className="small muted" style={{ marginTop: 4 }}>
              专业、成绩区间、英语区间、地域偏好，以及申请的学校、学院、方向、批次、状态和年度。不含姓名、学号和联系方式。
            </div>
            {notes.profile && (
              <div className="small" style={{ marginTop: 8, color: 'var(--text-2)' }}>
                {notes.profile}
              </div>
            )}
          </div>
          <Switch checked={!!data.consents.profile} onChange={(v) => setConsent('profile', v)} label="授权同步基本档案与申请信息" />
        </div>
        <div className="consent-card">
          <div className="grow">
            <div className="list-title">AI 对话</div>
            <div className="small muted" style={{ marginTop: 4 }}>
              你在 AI 定位与问答中的提问和回答。回答引用了材料原文时，会先移除对应内容再同步。
            </div>
            {notes.ai_chat && (
              <div className="small" style={{ marginTop: 8, color: 'var(--text-2)' }}>
                {notes.ai_chat}
              </div>
            )}
          </div>
          <Switch checked={!!data.consents.ai_chat} onChange={(v) => setConsent('ai_chat', v)} label="授权同步 AI 对话" />
        </div>
      </div>

      {/* ---- 实际待传字段 ---- */}
      <div className="section-title">实际待传字段</div>
      <div className="card">
        <div className="card-title">
          <span className="grow">即将上传的确切内容</span>
          <Tag tone={data.pending_count > 0 ? 'accent' : ''}>待传记录 {data.pending_count} 条</Tag>
        </div>
        {data.pending_count === 0 && !consentsOn ? (
          <Callout tone="plain">两个授权都处于关闭状态，没有任何待传内容，程序不会上传任何数据。</Callout>
        ) : data.pending_count === 0 ? (
          <Callout tone="plain">目前没有待传记录。</Callout>
        ) : null}

        <div className="kv" style={{ marginTop: 12 }}>
          <dt>基本档案</dt>
          <dd>
            {pendingProfile ? (
              <div className="kv" style={{ gridTemplateColumns: '92px 1fr' }}>
                {Object.keys(pendingProfile).map((k) => (
                  <React.Fragment key={k}>
                    <dt>{PROFILE_LABELS[k] || k}</dt>
                    <dd>{profileValue(pendingProfile[k])}</dd>
                  </React.Fragment>
                ))}
              </div>
            ) : (
              <span className="dim">没有待传的基本档案</span>
            )}
          </dd>
        </div>

        <div className="section-title">申请信息（{pendingApps.length} 条）</div>
        {pendingApps.length === 0 ? (
          <div className="small dim">没有待传的申请信息。</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>学校</th>
                <th>学院</th>
                <th>方向</th>
                <th>批次</th>
                <th>状态</th>
                <th>年度</th>
              </tr>
            </thead>
            <tbody>
              {pendingApps.map((a, i) => (
                <tr key={i}>
                  <td>{a.school || '—'}</td>
                  <td>{a.college || '—'}</td>
                  <td>{a.program || '—'}</td>
                  <td>{a.batch || '—'}</td>
                  <td>{a.status || '—'}</td>
                  <td>{a.year ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        <div className="section-title">AI 对话（{pendingMsgs.length} 条）</div>
        {pendingMsgs.length === 0 ? (
          <div className="small dim">没有待传的 AI 对话。</div>
        ) : (
          <div className="stack">
            {pendingMsgs.map((m, i) => (
              <div className="item-row" key={m.run_id || i} style={{ alignItems: 'flex-start' }}>
                <div className="grow">
                  <div className="small">
                    <b>问：</b>
                    {cut(m.question, 90)}
                  </div>
                  <div className="small muted">
                    <b>答：</b>
                    {cut(m.answer, 140)}
                  </div>
                </div>
                <Tag tone={m.redaction === 'quoted_material_removed' ? 'warn' : ''}>{m.redaction === 'quoted_material_removed' ? '已移除引用的材料原文' : '未引用材料原文'}</Tag>
              </div>
            ))}
          </div>
        )}

      </div>

      {/* ---- 白名单 ---- */}
      <div className="section-title">同步范围</div>
      <div className="card">
        <Callout tone="ok" icon={<ShieldCheck size={16} />}>
          <b>材料不上传，这条规则也适用于聊天记录。</b> 你的成绩单、个人陈述、获奖证书等文件始终留在本机。
        </Callout>
        <div className="card-title" style={{ marginTop: 16 }}>
          只同步这些字段
        </div>
        <table className="table">
          <thead>
            <tr>
              <th style={{ width: 160 }}>字段</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            {(data.whitelist || []).map((w) => (
              <tr key={w.field}>
                <td>{w.field}</td>
                <td className="muted">{w.desc}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="card-title" style={{ marginTop: 18 }}>
          这些内容永远不会上传
        </div>
        <div className="row wrap" style={{ gap: 8 }}>
          {(data.never_uploaded || []).map((t) => (
            <Tag key={t} outline>
              {t}
            </Tag>
          ))}
        </div>
      </div>

      {/* ---- AI 问答共享状态 ---- */}
      <div className="section-title">AI 问答共享状态</div>
      <div className="card">
        <p className="small muted" style={{ marginTop: 0 }}>
          AI 回答引用了材料原文时，会先移除对应内容再同步；无法可靠移除的消息整条留在本机。
        </p>
        <div className="grid-3">
          <div className="stat">
            <div className="num">{data.ai_stats?.shared ?? 0}</div>
            <div className="label">已共享或待发送</div>
          </div>
          <div className="stat">
            <div className="num">{data.ai_stats?.local_only ?? 0}</div>
            <div className="label">仅本机</div>
          </div>
          <div className="stat">
            <div className="num">{data.ai_stats?.blocked ?? 0}</div>
            <div className="label">未授权</div>
          </div>
        </div>
        {(data.ai_messages || []).length === 0 ? (
          <Empty title="还没有 AI 对话记录" desc="使用 AI 定位或问答后，这里会列出每条对话的共享状态。" />
        ) : (
          <div className="stack" style={{ marginTop: 14 }}>
            {data.ai_messages.map((m) => {
              const st = SHARE_STATUS[m.share_status] || { label: m.share_status, tone: '' }
              const redaction = redactionByRun[m.run_id]
              return (
                <div className="item-row" key={m.id} style={{ alignItems: 'flex-start' }}>
                  <div className="grow">
                    <div className="list-title">{cut(m.question, 60)}</div>
                    <div className="list-meta">
                      <span>{fmtDateTime(m.created_at)}</span>
                      {m.share_note && <span className={cx(m.share_status === 'local_only' ? 'dim' : 'muted')}>{m.share_note}</span>}
                      {redaction === 'quoted_material_removed' && <Tag tone="warn">已移除引用的材料原文</Tag>}
                    </div>
                  </div>
                  <Tag tone={st.tone}>{st.label}</Tag>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div className="section-title">同步状态</div>
      <div className="card">
        <div className="row wrap">
          <button className="btn" onClick={() => setConfirmClear(true)} disabled={busy === 'clear'}>
            <Trash2 size={14} /> 清除待发记录
          </button>
          <button className="btn danger" onClick={() => setConfirmDelete(true)} disabled={busy === 'delete'}>
            申请删除已同步数据
          </button>
        </div>

        <div className="divider" />
        <div className="kv">
          <dt>接入状态</dt>
          <dd>
            {data.config.enrolled ? '已接入' : '未接入'}
            {data.config.user_id ? ` · 用户标识 ${data.config.user_id}` : ''}
          </dd>
          <dt>上次同步</dt>
          <dd>{data.last_sync_at ? `${fmtDateTime(data.last_sync_at)}（${fmtAgo(data.last_sync_at)}）` : '从未同步'}</dd>
          <dt>最近错误</dt>
          <dd>{data.last_error ? <span style={{ color: 'var(--err)' }}>{data.last_error}</span> : '无'}</dd>
          {data.delete_requested_at && (
            <>
              <dt>删除申请</dt>
              <dd>{fmtDateTime(data.delete_requested_at)} 已提交，等待运营方处理</dd>
            </>
          )}
        </div>
      </div>

      {/* ---- 本地备份与恢复 ---- */}
      <div className="section-title">本地备份与恢复</div>
      <div className="card">
        <div className="card-title">
          <HardDrive size={15} />
          <span className="grow">备份</span>
          <button className="btn sm" onClick={() => createBackup()} disabled={busy === 'backup'}>
            {busy === 'backup' ? '备份中…' : '创建备份'}
          </button>
          <button className="btn sm" onClick={backupTo} disabled={busy === 'backup'}>
            备份到指定位置
          </button>
        </div>
        <p className="small muted" style={{ marginTop: -4 }}>
          备份包含数据库和材料原件。数据保存在固定的用户数据目录，移动或升级程序都不会丢失数据。
        </p>

        {backupsLoading ? (
          <Loading text="正在读取备份列表…" />
        ) : backups.length === 0 ? (
          <Empty title="还没有备份" desc="点“创建备份”会在程序的备份目录里生成一份压缩包。" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>文件</th>
                <th style={{ width: 100 }}>大小</th>
                <th style={{ width: 200 }}>时间</th>
                <th style={{ width: 90 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {backups.map((b) => (
                <tr key={b.path}>
                  <td>
                    <div className="truncate" title={b.path}>
                      {b.file_name}
                    </div>
                  </td>
                  <td className="nowrap">{fmtSize(b.size)}</td>
                  <td className="nowrap">
                    {fmtMtime(b.mtime)}
                    <span className="dim"> · {fmtAgo(new Date(b.mtime * 1000).toISOString())}</span>
                  </td>
                  <td>
                    <button className="btn sm" onClick={() => setRestoreTarget(b.path)} disabled={busy === 'restore'}>
                      恢复
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        <div className="hr-text">从其他位置恢复</div>
        {hasShell ? (
          <button className="btn" onClick={restoreFromFile}>
            <FolderDown size={14} /> 从文件恢复…
          </button>
        ) : (
          <div className="row">
            <input
              className="input"
              value={restorePath}
              placeholder="备份文件的完整路径，例如 D:\备份\保研备份-20260101.zip"
              onChange={(e) => setRestorePath(e.target.value)}
            />
            <button className="btn" onClick={() => restorePath.trim() && setRestoreTarget(restorePath.trim())} disabled={!restorePath.trim()}>
              恢复
            </button>
          </div>
        )}
        <div className="small dim" style={{ marginTop: 10 }}>
          恢复前程序会自动创建一份当前数据的备份，备份文件不会被修改。
        </div>
      </div>

      <Confirm
        open={confirmClear}
        title="清除待发记录"
        confirmText="清除"
        message="将删除所有尚未发送的待传记录，并把这些 AI 对话标记为不再共享。已经同步到运营后台的数据不受影响。"
        onConfirm={clearQueue}
        onCancel={() => setConfirmClear(false)}
      />

      <Confirm
        open={confirmDelete}
        title="申请删除已同步数据"
        danger
        confirmText="提交申请"
        message="提交后，运营方会删除这台设备已经同步过去的全部数据，本机的数据不受影响。处理完成前，你仍可以继续使用本机功能。"
        onConfirm={requestDelete}
        onCancel={() => setConfirmDelete(false)}
      />

      <Confirm
        open={!!restoreTarget}
        title="恢复备份"
        danger
        confirmText="恢复"
        message={
          <>
            将用这份备份覆盖当前数据。恢复前会自动创建一份当前数据的备份。
            <div className="small mono dim" style={{ marginTop: 8 }}>
              {restoreTarget}
            </div>
          </>
        }
        onConfirm={restore}
        onCancel={() => setRestoreTarget(null)}
      />
    </div>
  )
}

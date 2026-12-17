import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { Monitor, RefreshCw, Send, Server, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { fmtDateTime } from '../lib/format'
import { Callout, Confirm, Field, Loading, Tag, useToast } from './ui'

const SERVER = 'http://175.24.205.213'
type DeviceConfig = { email?: string; enrolled: boolean; user_id: string }
type Device = { device_id: string; mac_mask: string; bound_at: string; last_seen_at: string; current: boolean }
type Status = {
  allowed: boolean
  state: 'login' | 'bound' | 'unbound' | 'limit' | 'conflict' | 'offline' | 'revoked'
  message: string
  config: DeviceConfig
  devices: Device[]
}

type LoginProps = { config: DeviceConfig; reload: () => Promise<void> }

function Activation({ config, reload }: LoginProps) {
  const { push: notify } = useToast()
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)

  async function activate(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    try {
      await api('/api/privacy/activate', { method: 'POST', body: { server_url: SERVER, code: code.trim() } })
      setCode('')
      await reload()
      notify('激活成功，正在检查设备', 'ok')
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
      <p className="small muted">输入管理员提供的一次性激活码，登录后自动尝试绑定本机。</p>
      <form onSubmit={activate}>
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
        method: 'POST', body: { server_url: SERVER, email: email.trim(), code: action === 'login' ? code : '' },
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
      <p className="small muted">首次登录自动注册。绑定后如需换账号，请先解绑本机。</p>
      <div>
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
          // 发码时只校验邮箱，验证码留到登录时校验。
          const inputs = e.currentTarget.form!.querySelectorAll<HTMLInputElement>('input[type=email]')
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


type Action = 'status' | 'bind' | 'unbind'
type DeviceContext = {
  status: Status
  busy: boolean
  run: (action: Action, device?: Device) => Promise<void>
}
const Devices = createContext<DeviceContext | null>(null)

export function DeviceList() {
  const { status, busy, run } = useContext(Devices)!
  const [selected, select] = useState<Device | null>(null)
  return (
    <div className="card">
      <div className="card-title">
        <Monitor size={16} /><span className="grow">已绑定设备</span>
        <Tag tone={status.devices.length >= 2 ? 'warn' : 'ok'}>{status.devices.length} / 2 台</Tag>
        <button className="btn sm" disabled={busy} onClick={() => run('status')}><RefreshCw size={13} /> 刷新</button>
      </div>
      <p className="small muted">每个账号最多绑定两台设备，每台设备只能绑定一个账号。换账号前请先解绑本机。</p>
      {status.devices.map(device => (
        <div className="item-row" key={device.device_id}>
          <div style={{ flex: 1 }}>
            <div className="list-title">{device.current ? '本机' : '其他设备'} · <span className="mono">{device.mac_mask}</span></div>
            <div className="list-meta">
              <span>绑定于 {fmtDateTime(device.bound_at)}</span>
              <span>最近在线 {fmtDateTime(device.last_seen_at)}</span>
            </div>
          </div>
          <button className="btn sm danger" disabled={busy} onClick={() => select(device)}>解绑</button>
        </div>
      ))}
      {!status.devices.length && <p className="small muted">当前账号还没有绑定设备。</p>}
      {status.state === 'unbound' && status.devices.length < 2 && (
        <button className="btn primary" style={{ marginTop: 14 }} disabled={busy} onClick={() => run('bind')}>绑定本机</button>
      )}
      <Confirm open={!!selected} title={selected?.current ? '解绑本机？' : '解绑这台设备？'} danger confirmText="确认解绑"
        message={selected?.current ? '解绑后将退出工作区。本机档案和材料仍会保留，换人使用前请先处理个人资料。' : '设备 ' + selected?.mac_mask + ' 下次联网验证时将退出工作区。'}
        onCancel={() => select(null)} onConfirm={() => { if (selected) void run('unbind', selected); select(null) }} />
    </div>
  )
}

export function DeviceGate({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState(false)
  const request = useRef(0)
  const changing = useRef(false)
  const run = useCallback(async (action: Action, device?: Device) => {
    // 绑定和解绑期间暂停轮询，旧的探活结果也不能重新放行。
    if (changing.current) return
    changing.current = action !== 'status'
    const id = ++request.current
    setBusy(true)
    if (device?.current) setStatus(null)
    try {
      const next = await api<Status>('/api/devices/' + action, {
        body: action === 'status' ? undefined : device ? { device_id: device.device_id } : {},
        signal: AbortSignal.timeout(30000),
      })
      if (id !== request.current) return
      if (!next.config || !Array.isArray(next.devices)) throw new Error('无法读取设备验证结果')
      setStatus(next)
    } catch (error: any) {
      if (id !== request.current) return
      setStatus({ allowed: false, state: 'offline', devices: [], config: { enrolled: false, user_id: '' },
        message: error.name === 'TimeoutError' ? '设备验证超时，请检查网络后重试。' : error.message })
    } finally {
      if (id === request.current) {
        changing.current = false
        setBusy(false)
      }
    }
  }, [])

  useEffect(() => {
    const refresh = () => void run('status')
    const visible = () => { if (!document.hidden) refresh() }
    refresh()
    const timer = window.setInterval(refresh, 60000)
    document.addEventListener('visibilitychange', visible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [run])

  if (!status) return <Loading large text="正在联网验证设备…" />
  const allowed = status.allowed === true && status.state === 'bound'
  return (
    <Devices.Provider value={{ status, busy, run }}>
      {allowed ? children : (
        <main style={{ height: '100%', overflowY: 'auto' }}>
          <div className="main-inner" style={{ maxWidth: 740 }}>
            <div className="page-head">
              <div className="grow">
                <div className="small muted">保研全流程管理</div>
                <h1>设备验证</h1>
              </div>
              <button className="btn" disabled={busy} onClick={() => run('status')}>
                <RefreshCw size={14} />{busy ? '验证中…' : '重新验证'}
              </button>
            </div>
            <div className="stack">
              {status.message && <div role="status"><Callout tone={status.state === 'offline' ? 'err' : 'info'}>{status.message}</Callout></div>}
              <div className="card">
                <div className="card-title"><ShieldCheck size={16} /> 登录前请确认</div>
                <p>为核验设备绑定，客户端会提交设备公钥，并用服务器公钥加密上传网卡的完整永久 MAC 地址。完整地址仅管理员可见，设备列表显示掩码。</p>
                <p className="small" style={{ color: 'var(--err)', marginBottom: 0 }}>服务器 {SERVER} 使用 HTTP。激活码、验证码、登录令牌和业务数据有被截获或篡改的风险。请仅在可信网络中使用。</p>
              </div>
              {status.config.enrolled && status.state !== 'offline' && <DeviceList />}
              <Activation key={status.config.user_id} config={status.config} reload={() => run('bind')} />
            </div>
          </div>
        </main>
      )}
    </Devices.Provider>
  )
}

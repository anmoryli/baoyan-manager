import GrowthSummary from '../components/GrowthSummary'
import { ResizeHandle } from '../components/ResizeHandle'
import { usePages } from '../components/Paging'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AlertTriangle, Bell, Calendar as CalendarIcon, ChevronLeft, ChevronRight, ExternalLink, List, Mail, Plus, RefreshCw, Send, Trash2 } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import { openExternal } from '../lib/bridge'
import type { EventItem } from '../lib/types'
import { countdown, cx, fmtAgo, fmtDate, fmtDateTime, toLocalInput, todayStr, weekday } from '../lib/format'
import { Callout, Confirm, Empty, Field, Loading, Modal, Segmented, Switch, Tabs, Tag, useToast } from '../components/ui'
import { AskAiButton } from '../components/AskAiButton'

type Tab = 'calendar' | 'list' | 'growth' | 'mail'

type MonthEntry = EventItem & { source?: string }
type MonthData = { year: number; month: number; days: Record<string, MonthEntry[]>; first_weekday: number; days_in_month: number }

type EventForm = {
  id: number | null
  kind: string
  title: string
  starts_at: string
  ends_at: string
  is_official: boolean
  application_id: string
  remind_offsets: number[]
  custom_offset: string
  remind_enabled: boolean
  done: boolean
  note: string
  source_url: string
}

type MailSettings = {
  host: string
  port: number
  security: string
  username: string
  from_name: string
  recipient: string
  enabled: boolean
  has_password: boolean
}
type MailForm = {
  host: string
  port: string
  security: string
  username: string
  password: string
  from_name: string
  recipient: string
  enabled: boolean
}

const KINDS = ['报名开始', '报名截止', '提交材料', '笔试', '面试', '复试', '待录取确认', '个人计划']
const OFFICIAL_KINDS = new Set(['报名开始', '报名截止', '提交材料', '笔试', '面试', '复试', '待录取确认'])
const DOW = ['一', '二', '三', '四', '五', '六', '日']

const PRESET_OFFSETS = [
  { minutes: 1440, label: '提前 1 天' },
  { minutes: 4320, label: '提前 3 天' },
  { minutes: 10080, label: '提前 1 周' },
  { minutes: 60, label: '提前 1 小时' },
]
const PRESET_MINUTES = PRESET_OFFSETS.map((o) => o.minutes)

const pad = (n: number) => String(n).padStart(2, '0')
const hm = (s?: string | null) => (s && s.length > 10 ? s.slice(11, 16) : '')

function offsetLabel(minutes: number): string {
  const hit = PRESET_OFFSETS.find((o) => o.minutes === minutes)
  if (hit) return hit.label
  if (minutes >= 1440 && minutes % 1440 === 0) return `提前 ${minutes / 1440} 天`
  if (minutes >= 60 && minutes % 60 === 0) return `提前 ${minutes / 60} 小时`
  return `提前 ${minutes} 分钟`
}

function appLabel(a: any): string {
  if (!a) return ''
  return a.title || [a.school_name, a.college_name, a.program_name, a.batch].filter(Boolean).join(' ')
}

function eventAppName(ev: EventItem): string {
  const a = ev.application
  if (!a) return ''
  return [a.school_name, a.college_name, a.program_name, a.batch].filter(Boolean).join(' ')
}

function remindText(ev: EventItem): string {
  if (!ev.remind_enabled) return '提醒已关闭'
  const offs = ev.remind_offsets || []
  if (!offs.length) return '未设置提醒'
  return `提醒：${offs.map(offsetLabel).join('、')}`
}

function blankForm(date?: string, applicationId?: string | null): EventForm {
  return {
    id: null,
    kind: '个人计划',
    title: '',
    starts_at: date ? `${date}T09:00` : '',
    ends_at: '',
    is_official: false,
    application_id: applicationId ? String(applicationId) : '',
    remind_offsets: [60],
    custom_offset: '',
    remind_enabled: true,
    done: false,
    note: '',
    source_url: '',
  }
}

export default function Schedule() {
  const { reminders, refreshReminders, refreshHome } = useApp()
  const { push: notify } = useToast()
  const [sp, setSp] = useSearchParams()

  const tabParam = sp.get('tab')
  const tab: Tab = tabParam === 'mail' || tabParam === 'list' || tabParam === 'growth' ? tabParam : 'calendar'
  const eventParam = sp.get('event')
  const applicationParam = sp.get('application')

  const [ym, setYm] = useState(() => {
    const d = new Date()
    return { y: d.getFullYear(), m: d.getMonth() + 1 }
  })
  const [monthData, setMonthData] = useState<MonthData | null>(null)
  const [monthLoading, setMonthLoading] = useState(true)
  const [events, setEvents] = useState<EventItem[]>([])
  const [eventsLoading, setEventsLoading] = useState(true)
  const [kinds, setKinds] = useState<string[]>(KINDS)
  const [upcoming, setUpcoming] = useState<EventItem[]>([])
  const [apps, setApps] = useState<any[]>([])
  const [timeline, setTimeline] = useState<EventItem[]>([])
  const [timelineLoading, setTimelineLoading] = useState(false)

  const [onlyUndone, setOnlyUndone] = useState(false)
  const [kindFilter, setKindFilter] = useState('')

  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState<EventForm | null>(null)
  const [saving, setSaving] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const openedEventRef = useRef<string | null>(null)

  const setParam = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(sp)
      for (const [k, v] of Object.entries(patch)) {
        if (v === null) next.delete(k)
        else next.set(k, v)
      }
      setSp(next, { replace: true })
    },
    [sp, setSp],
  )

  // ---------------------------------------------------------------- 数据

  const loadMonth = useCallback(
    async (y: number, m: number) => {
      setMonthLoading(true)
      try {
        const r = await api<MonthData>('/api/events/month', { query: { year: y, month: m } })
        setMonthData(r)
      } catch (e: any) {
        notify(e?.message || '读取月历失败', 'err')
      } finally {
        setMonthLoading(false)
      }
    },
    [notify],
  )

  const loadEvents = useCallback(async () => {
    try {
      const r = await api<{ items: EventItem[]; kinds: string[] }>('/api/events', { query: { include_done: 1 } })
      setEvents(r.items || [])
      if (r.kinds && r.kinds.length) setKinds(r.kinds)
    } catch (e: any) {
      notify(e?.message || '读取日程失败', 'err')
    } finally {
      setEventsLoading(false)
    }
  }, [notify])

  const loadUpcoming = useCallback(async () => {
    try {
      const r = await api<{ items: EventItem[] }>('/api/events/upcoming', { query: { limit: 12 } })
      setUpcoming(r.items || [])
    } catch {
      /* 右侧列表失败不打断主界面 */
    }
  }, [])

  const loadTimeline = useCallback(
    async (appId: string | null) => {
      if (!appId) {
        setTimeline([])
        return
      }
      setTimelineLoading(true)
      try {
        const r = await api<{ items: EventItem[] }>('/api/events', { query: { application_id: appId, include_done: 1 } })
        setTimeline(r.items || [])
      } catch (e: any) {
        notify(e?.message || '读取申请时间线失败', 'err')
      } finally {
        setTimelineLoading(false)
      }
    },
    [notify],
  )

  const refreshData = useCallback(async () => {
    await Promise.all([loadMonth(ym.y, ym.m), loadEvents(), loadUpcoming(), loadTimeline(applicationParam)])
    refreshReminders()
    refreshHome()
  }, [loadMonth, loadEvents, loadUpcoming, loadTimeline, ym.y, ym.m, applicationParam, refreshReminders, refreshHome])

  useEffect(() => {
    loadMonth(ym.y, ym.m)
  }, [ym.y, ym.m, loadMonth])

  useEffect(() => {
    loadEvents()
    loadUpcoming()
    api<{ items: any[] }>('/api/applications')
      .then((r) => setApps(r.items || []))
      .catch(() => {})
  }, [loadEvents, loadUpcoming])

  useEffect(() => {
    loadTimeline(applicationParam)
  }, [applicationParam, loadTimeline])

  // ---------------------------------------------------------------- 弹窗

  const openCreate = useCallback((date?: string, applicationId?: string | null) => {
    setForm(blankForm(date, applicationId))
    setModalOpen(true)
  }, [])

  const openEvent = useCallback((ev: EventItem) => {
    const offsets = (ev.remind_offsets || []).map((n) => Number(n)).filter((n) => Number.isFinite(n))
    setForm({
      id: Number(ev.id),
      kind: ev.kind,
      title: ev.title,
      starts_at: toLocalInput(ev.starts_at),
      ends_at: toLocalInput(ev.ends_at),
      is_official: !!ev.is_official,
      application_id: ev.application_id ? String(ev.application_id) : '',
      remind_offsets: offsets.filter((n) => PRESET_MINUTES.includes(n)),
      custom_offset: offsets.filter((n) => !PRESET_MINUTES.includes(n)).join(', '),
      remind_enabled: !!ev.remind_enabled,
      done: !!ev.done,
      note: ev.note || '',
      source_url: ev.source_url || '',
    })
    setModalOpen(true)
  }, [])

  // URL 参数 event=<id>：打开对应日程详情
  useEffect(() => {
    if (!eventParam || eventsLoading) return
    if (openedEventRef.current === eventParam) return
    openedEventRef.current = eventParam
    const ev = events.find((x) => String(x.id) === eventParam)
    if (ev) openEvent(ev)
    else notify('找不到这个日程，可能已被删除', 'err')
  }, [eventParam, events, eventsLoading, openEvent, notify])

  const closeModal = useCallback(() => {
    setModalOpen(false)
    setForm(null)
    setConfirmDelete(false)
    if (sp.get('event')) setParam({ event: null })
  }, [sp, setParam])

  const collectOffsets = (f: EventForm): number[] => {
    const custom = f.custom_offset
      .split(/[,，\s]+/)
      .map((s) => parseInt(s, 10))
      .filter((n) => Number.isFinite(n) && n > 0)
    return Array.from(new Set([...f.remind_offsets, ...custom])).sort((a, b) => a - b)
  }

  const save = async () => {
    if (!form) return
    if (!form.starts_at) {
      notify('请选择开始时间', 'err')
      return
    }
    const title = form.title.trim() || form.kind
    const offsets = collectOffsets(form)
    setSaving(true)
    try {
      if (form.id === null) {
        await api('/api/events', {
          body: {
            kind: form.kind,
            title,
            starts_at: form.starts_at,
            ends_at: form.ends_at || null,
            is_official: form.is_official,
            application_id: form.application_id ? Number(form.application_id) : null,
            remind_offsets: offsets,
            remind_enabled: form.remind_enabled,
            note: form.note,
            source_url: form.source_url,
          },
        })
        notify('已添加到日程', 'ok')
      } else {
        const original = events.find((x) => Number(x.id) === form.id)
        const payload: Record<string, any> = {}
        if (original) {
          if (form.kind !== original.kind) payload.kind = form.kind
          if (title !== original.title) payload.title = title
          if (form.starts_at !== toLocalInput(original.starts_at)) payload.starts_at = form.starts_at
          if (form.ends_at !== toLocalInput(original.ends_at)) payload.ends_at = form.ends_at || null
          if (form.is_official !== !!original.is_official) payload.is_official = form.is_official
          if (form.application_id !== (original.application_id ? String(original.application_id) : '')) {
            payload.application_id = form.application_id ? Number(form.application_id) : null
          }
          const origOffsets = (original.remind_offsets || []).map(Number).sort((a, b) => a - b)
          if (JSON.stringify(offsets) !== JSON.stringify(origOffsets)) payload.remind_offsets = offsets
          if (form.remind_enabled !== !!original.remind_enabled) payload.remind_enabled = form.remind_enabled
          if (form.note !== (original.note || '')) payload.note = form.note
          if (form.source_url !== (original.source_url || '')) payload.source_url = form.source_url
        } else {
          Object.assign(payload, {
            kind: form.kind,
            title,
            starts_at: form.starts_at,
            ends_at: form.ends_at || null,
            is_official: form.is_official,
            application_id: form.application_id ? Number(form.application_id) : null,
            remind_offsets: offsets,
            remind_enabled: form.remind_enabled,
            note: form.note,
            source_url: form.source_url,
          })
        }
        const rescheduled = payload.starts_at !== undefined
        await api(`/api/events/${form.id}`, { method: 'PATCH', body: payload })
        notify(rescheduled ? '已改期，旧时间的待发提醒已作废' : '日程已保存', 'ok')
      }
      setModalOpen(false)
      setForm(null)
      await refreshData()
    } catch (e: any) {
      notify(e?.message || '保存失败', 'err')
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!form || form.id === null) return
    try {
      await api(`/api/events/${form.id}`, { method: 'DELETE' })
      setConfirmDelete(false)
      setModalOpen(false)
      setForm(null)
      if (sp.get('event')) setParam({ event: null })
      await refreshData()
      notify('日程已删除', 'ok')
    } catch (e: any) {
      notify(e?.message || '删除失败', 'err')
    }
  }

  const toggleDone = async (ev: EventItem) => {
    try {
      await api(`/api/events/${ev.id}`, { method: 'PATCH', body: { done: !ev.done } })
      await refreshData()
      notify(ev.done ? '已取消完成标记' : '已标记为完成', 'ok')
    } catch (e: any) {
      notify(e?.message || '更新失败', 'err')
    }
  }

  const toggleDoneInModal = async () => {
    if (!form || form.id === null) return
    const next = !form.done
    try {
      await api(`/api/events/${form.id}`, { method: 'PATCH', body: { done: next } })
      setForm({ ...form, done: next })
      await refreshData()
      notify(next ? '已标记为完成' : '已取消完成标记', 'ok')
    } catch (e: any) {
      notify(e?.message || '更新失败', 'err')
    }
  }

  // ---------------------------------------------------------------- 月历

  const today = todayStr()
  const monthMatches = !!monthData && monthData.year === ym.y && monthData.month === ym.m
  const cells = useMemo(() => {
    if (!monthData) return []
    const lead = Math.max(0, Math.min(6, Number(monthData.first_weekday) || 0))
    const total = monthData.days_in_month
    const prevLast = new Date(ym.y, ym.m - 1, 0).getDate()
    const out: { key: string; date: string | null; num: number; events: MonthEntry[] }[] = []
    for (let i = lead - 1; i >= 0; i--) out.push({ key: `prev-${i}`, date: null, num: prevLast - i, events: [] })
    for (let d = 1; d <= total; d++) {
      const ds = `${ym.y}-${pad(ym.m)}-${pad(d)}`
      out.push({ key: ds, date: ds, num: d, events: monthData.days[ds] || [] })
    }
    const tail = (7 - (out.length % 7)) % 7
    for (let i = 1; i <= tail; i++) out.push({ key: `next-${i}`, date: null, num: i, events: [] })
    return out
  }, [monthData, ym.y, ym.m])

  const shiftMonth = (delta: number) => {
    setYm((cur) => {
      const d = new Date(cur.y, cur.m - 1 + delta, 1)
      return { y: d.getFullYear(), m: d.getMonth() + 1 }
    })
  }
  const goToday = () => {
    const d = new Date()
    setYm({ y: d.getFullYear(), m: d.getMonth() + 1 })
  }

  const clickEntry = (ev: MonthEntry) => {
    if (ev.source === 'application' && ev.application_id) {
      setParam({ application: String(ev.application_id) })
      return
    }
    openEvent(ev)
  }

  // ---------------------------------------------------------------- 列表

  const filtered = useMemo(
    () => events.filter((e) => (!onlyUndone || !e.done) && (!kindFilter || e.kind === kindFilter)),
    [events, onlyUndone, kindFilter],
  )
  const paged = usePages(filtered, kindFilter + onlyUndone)
  const groups = useMemo(() => {
    const map = new Map<string, EventItem[]>()
    for (const e of paged.rows) {
      const key = (e.starts_at || '').slice(0, 7) || '未定时间'
      const arr = map.get(key)
      if (arr) arr.push(e)
      else map.set(key, [e])
    }
    return Array.from(map.entries())
  }, [paged.rows])

  // ---------------------------------------------------------------- 时间线

  const timelineApp = useMemo(() => apps.find((a) => String(a.id) === applicationParam), [apps, applicationParam])

  // ---------------------------------------------------------------- 渲染

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>保研日程</h1>
          <div className="page-desc">报名起止、材料提交、笔面试和个人计划都集中在这里；到点前会按你设置的提前量发送邮件提醒。</div>
        </div>
        <div className="page-actions">
          <AskAiButton
            question="请结合我的申请、材料和日程，检查已逾期及近期截止事项，给出可执行的时间安排。"
            context={{ page: 'schedule', ...(eventParam && Number(eventParam) > 0 ? { event_id: Number(eventParam) } : {}), ...(applicationParam && Number(applicationParam) > 0 ? { application_id: Number(applicationParam) } : {}) }}
          />
          <button className="btn primary" onClick={() => openCreate(today)}>
            <Plus size={14} /> 新建日程
          </button>
        </div>
      </div>

      {applicationParam && (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="card-title">
            <span className="grow truncate">申请时间线{appLabel(timelineApp) ? `：${appLabel(timelineApp)}` : ''}</span>
            <button className="btn sm" onClick={() => openCreate(timelineApp?.deadline || today, applicationParam)}>
              <Plus size={13} /> 添加节点
            </button>
            <button className="btn sm ghost" onClick={() => setParam({ application: null })}>
              收起
            </button>
          </div>
          {timelineLoading ? (
            <Loading text="正在读取时间线…" />
          ) : timeline.length === 0 ? (
            <Empty title="这个申请还没有日程节点" desc="点“添加节点”记录报名截止、材料提交或笔面试时间。" />
          ) : (
            <div className="timeline">
              {timeline.map((ev) => (
                <div key={ev.id} className={cx('tl-item', ev.done && 'done', !ev.is_official && 'personal')} onClick={() => openEvent(ev)} style={{ cursor: 'pointer' }}>
                  <div className="row wrap" style={{ gap: 8 }}>
                    <b className={cx(ev.done && 'dim')}>{ev.title}</b>
                    <Tag tone={ev.is_official ? 'accent' : 'info'}>{ev.is_official ? '院方截止时间' : '个人计划'}</Tag>
                    <Tag>{ev.kind}</Tag>
                  </div>
                  <div className="small muted">
                    {fmtDateTime(ev.starts_at)} {weekday(ev.starts_at)}
                    {ev.done ? ' · 已完成' : ` · ${countdown(ev.starts_at).text}`}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <Tabs
        tabs={[
          { key: 'calendar' as Tab, label: '日历', icon: <CalendarIcon size={14} /> },
          { key: 'list' as Tab, label: '列表', icon: <List size={14} /> },
          { key: 'growth' as Tab, label: '成长待办' },
          { key: 'mail' as Tab, label: '邮件提醒', icon: <Mail size={14} />, count: reminders?.missed_count || 0 },
        ]}
        value={tab}
        onChange={(t) => setParam({ tab: t === 'calendar' ? null : t })}
      />

      {tab === 'calendar' && (
        <div className="split resizable-grid from-right">
        <ResizeHandle pane="calendar" />
          <div>
            <div className="row" style={{ marginBottom: 10 }}>
              <button className="btn icon" onClick={() => shiftMonth(-1)} aria-label="上个月">
                <ChevronLeft size={16} />
              </button>
              <h2 style={{ minWidth: 132, textAlign: 'center' }}>
                {ym.y} 年 {ym.m} 月
              </h2>
              <button className="btn icon" onClick={() => shiftMonth(1)} aria-label="下个月">
                <ChevronRight size={16} />
              </button>
              <button className="btn sm" onClick={goToday}>
                今天
              </button>
              <span className="grow" />
              {monthLoading && (
                <span className="small dim">
                  <span className="spinner" /> 载入中
                </span>
              )}
            </div>

            {monthMatches ? (
              <div className="cal">
                {DOW.map((d) => (
                  <div className="cal-dow" key={d}>
                    周{d}
                  </div>
                ))}
                {cells.map((c) => (
                  <div
                    key={c.key}
                    className={cx('cal-day', !c.date && 'other', c.date === today && 'today')}
                    onClick={() => c.date && openCreate(c.date)}
                    style={{ cursor: c.date ? 'pointer' : 'default' }}
                  >
                    <span className="cal-num">{c.num}</span>
                    {c.events.map((ev) => (
                      <div
                        key={String(ev.id)}
                        className={cx('cal-ev', ev.is_official ? 'official' : 'personal', ev.done && 'done')}
                        title={`${ev.title} · ${fmtDateTime(ev.starts_at)}`}
                        onClick={(e) => {
                          e.stopPropagation()
                          clickEntry(ev)
                        }}
                      >
                        {hm(ev.starts_at)} {ev.title}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ) : monthLoading ? (
              <Loading text="正在读取月历…" />
            ) : (
              <Empty title="月历读取失败" desc="请稍后重试。" action={<button className="btn sm" onClick={() => loadMonth(ym.y, ym.m)}>重新读取</button>} />
            )}

            <div className="row wrap small muted" style={{ marginTop: 10, gap: 8 }}>
              <span>图例</span>
              <span className="cal-ev official">院方截止时间</span>
              <span className="cal-ev personal">个人计划</span>
              <span className="dim">点击日期空白处可在当天新建日程</span>
            </div>
          </div>

          <div>
            <h2 style={{ marginBottom: 10 }}>近期截止</h2>
            <div className="card" style={{ padding: '6px 16px' }}>
              {upcoming.length === 0 ? (
                <Empty title="暂无临近节点" desc="从通知创建申请后，报名起止会自动加入日程。" />
              ) : (
                upcoming.map((ev) => {
                  const d = new Date(`${(ev.starts_at || '').slice(0, 10)}T00:00`)
                  const cd = countdown(ev.starts_at)
                  return (
                    <div className="deadline-row" key={ev.id} onClick={() => openEvent(ev)} style={{ cursor: 'pointer' }}>
                      <div className="deadline-when">
                        <div className="d">{isNaN(d.getTime()) ? '—' : d.getDate()}</div>
                        <div className="m">{isNaN(d.getTime()) ? '' : `${d.getMonth() + 1}月`}</div>
                      </div>
                      <div className="grow">
                        <div style={{ fontWeight: 700, fontSize: 13.5 }}>{ev.title}</div>
                        <div className="list-meta">
                          <span>{ev.kind}</span>
                          <Tag tone={ev.is_official ? 'accent' : 'info'}>{ev.is_official ? '院方截止时间' : '个人计划'}</Tag>
                          <span>{fmtDate(ev.starts_at)}</span>
                        </div>
                      </div>
                      <span className={cx('tag', cd.tone === 'dim' ? '' : cd.tone)} style={{ alignSelf: 'center' }}>
                        {cd.text}
                      </span>
                    </div>
                  )
                })
              )}
            </div>
            <div className="small dim" style={{ marginTop: 10 }}>
              提醒服务：{!reminders ? '状态未知' : reminders.state === 'running' ? '运行中' : '已暂停'} · 上次检查 {fmtAgo(reminders?.last_check_at)}
            </div>
          </div>
        </div>
      )}

      {tab === 'list' && (
        <div>
          <div className="filter-bar">
            <label className="checkbox">
              <input type="checkbox" checked={onlyUndone} onChange={(e) => setOnlyUndone(e.target.checked)} />
              只看未完成
            </label>
            <select className="select" value={kindFilter} onChange={(e) => setKindFilter(e.target.value)} aria-label="按类型筛选">
              <option value="">全部类型</option>
              {kinds.map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
            <span className="grow" />
            <span className="small dim">共 {filtered.length} 条</span>
            <button className="btn sm" onClick={loadEvents}>
              <RefreshCw size={13} /> 刷新
            </button>
          </div>

          {paged.controls}
          {eventsLoading ? (
            <Loading text="正在读取日程…" />
          ) : groups.length === 0 ? (
            <Empty title="没有符合条件的日程" desc="可以换个筛选条件，或直接新建一条日程。" action={<button className="btn sm primary" onClick={() => openCreate(today)}>新建日程</button>} />
          ) : (
            groups.map(([month, items]) => (
              <div key={month}>
                <div className="section-title">{month === '未定时间' ? month : `${month.slice(0, 4)} 年 ${Number(month.slice(5, 7))} 月`}</div>
                {items.map((ev) => (
                  <div
                    key={ev.id}
                    className="item-row"
                    onClick={() => openEvent(ev)}
                    style={{ cursor: 'pointer', opacity: ev.done ? 0.6 : undefined, alignItems: 'flex-start' }}
                  >
                    <input
                      type="checkbox"
                      checked={!!ev.done}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleDone(ev)}
                      style={{ marginTop: 4, accentColor: 'var(--accent)' }}
                      aria-label={`标记「${ev.title}」为完成`}
                    />
                    <div className="nowrap small muted" style={{ width: 104, flex: '0 0 104px', paddingTop: 2 }}>
                      <div>
                        {fmtDate(ev.starts_at)} {weekday(ev.starts_at)}
                      </div>
                      <div className="dim">{hm(ev.starts_at) || '全天'}</div>
                    </div>
                    <div className="grow">
                      <div className="list-title truncate" style={ev.done ? { textDecoration: 'line-through', color: 'var(--text-3)' } : undefined}>
                        {ev.title}
                      </div>
                      <div className="list-meta">
                        <Tag>{ev.kind}</Tag>
                        <Tag tone={ev.is_official ? 'accent' : 'info'}>{ev.is_official ? '院方截止时间' : '个人计划'}</Tag>
                        {eventAppName(ev) && <span>{eventAppName(ev)}</span>}
                        <span className="dim">{remindText(ev)}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'growth' && <GrowthSummary events={events} />}
      {tab === 'mail' && <MailTab />}

      <Modal
        open={modalOpen && !!form}
        title={form?.id === null ? '新建日程' : '日程详情'}
        onClose={closeModal}
        footer={
          form ? (
            <>
              {form.id !== null && (
                <>
                  <button className="btn danger" onClick={() => setConfirmDelete(true)}>
                    <Trash2 size={14} /> 删除
                  </button>
                  <button className="btn" onClick={toggleDoneInModal}>
                    {form.done ? '取消完成' : '标记完成'}
                  </button>
                </>
              )}
              <span style={{ flex: 1 }} />
              <button className="btn" onClick={closeModal}>
                取消
              </button>
              <button className="btn primary" onClick={save} disabled={saving}>
                {saving ? '保存中…' : form.id === null ? '创建' : '保存'}
              </button>
            </>
          ) : null
        }
      >
        {form && (
          <div className="stack">
            <div className="form-grid">
              <Field label="事项类型">
                <select
                  className="select"
                  value={form.kind}
                  onChange={(e) => {
                    const kind = e.target.value
                    // 切换类型时把时间性质调成常见默认，仍可在下面手动改
                    setForm({ ...form, kind, is_official: OFFICIAL_KINDS.has(kind) })
                  }}
                >
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="标题">
                <input className="input" value={form.title} placeholder="留空则使用事项类型" onChange={(e) => setForm({ ...form, title: e.target.value })} />
              </Field>
              <Field label="开始时间">
                <input className="input" type="datetime-local" value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} />
              </Field>
              <Field label="结束时间（可选）">
                <input className="input" type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} />
              </Field>
              <Field label="时间性质" hint="院方截止时间来自招生单位，个人计划是你自己安排的时间。">
                <Segmented
                  options={[
                    { key: 'official', label: '院方截止时间' },
                    { key: 'personal', label: '个人计划时间' },
                  ]}
                  value={form.is_official ? 'official' : 'personal'}
                  onChange={(v) => setForm({ ...form, is_official: v === 'official' })}
                />
              </Field>
              <Field label="关联申请（可选）">
                <select className="select" value={form.application_id} onChange={(e) => setForm({ ...form, application_id: e.target.value })}>
                  <option value="">不关联申请</option>
                  {apps.map((a) => (
                    <option key={a.id} value={a.id}>
                      {appLabel(a)}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="提醒" full>
                <div className="row wrap" style={{ gap: '6px 14px' }}>
                  {PRESET_OFFSETS.map((o) => (
                    <label className="checkbox" key={o.minutes}>
                      <input
                        type="checkbox"
                        checked={form.remind_offsets.includes(o.minutes)}
                        onChange={() =>
                          setForm({
                            ...form,
                            remind_offsets: form.remind_offsets.includes(o.minutes) ? form.remind_offsets.filter((n) => n !== o.minutes) : [...form.remind_offsets, o.minutes],
                          })
                        }
                      />
                      {o.label}
                    </label>
                  ))}
                  <label className="checkbox">
                    自定义
                    <input
                      className="input sm"
                      style={{ width: 96 }}
                      value={form.custom_offset}
                      placeholder="分钟"
                      inputMode="numeric"
                      onChange={(e) => setForm({ ...form, custom_offset: e.target.value })}
                    />
                  </label>
                </div>
              </Field>
              <Field label="启用提醒">
                <div className="row">
                  <Switch checked={form.remind_enabled} onChange={(v) => setForm({ ...form, remind_enabled: v })} label="启用提醒" />
                  <span className="small muted">{form.remind_enabled ? '到点前按上面的提前量发送邮件' : '不会为这个日程发送邮件'}</span>
                </div>
              </Field>
              <Field label="原文链接（可选）">
                <div className="row">
                  <input className="input" value={form.source_url} placeholder="https://" onChange={(e) => setForm({ ...form, source_url: e.target.value })} />
                  {form.source_url && (
                    <button className="btn icon" onClick={() => openExternal(form.source_url)} aria-label="打开原文链接">
                      <ExternalLink size={14} />
                    </button>
                  )}
                </div>
              </Field>
              <Field label="备注" full>
                <textarea className="textarea" value={form.note} placeholder="例如：官网未注明具体时间，按当日 23:59 提醒" onChange={(e) => setForm({ ...form, note: e.target.value })} />
              </Field>
            </div>
            {form.id !== null && (
              <div className="small dim">
                改期后，按旧时间排好的待发提醒会自动作废，并按新时间重新计算。
              </div>
            )}
          </div>
        )}
      </Modal>

      <Confirm
        open={confirmDelete}
        title="删除日程"
        danger
        confirmText="删除"
        message="删除后无法恢复，这个日程的提醒记录也会一并清除。"
        onConfirm={remove}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  )
}

// ================================================================ 邮件提醒

const LOG_STATUS: Record<string, { label: string; tone: string }> = {
  sent: { label: '已发送', tone: 'ok' },
  failed: { label: '失败', tone: 'err' },
  missed: { label: '已错过', tone: 'warn' },
  pending: { label: '待发送', tone: '' },
  skipped: { label: '已作废', tone: '' },
}

function MailTab() {
  const { reminders, refreshReminders } = useApp()
  const { push: notify } = useToast()
  const [form, setForm] = useState<MailForm | null>(null)
  const [hasPassword, setHasPassword] = useState(false)
  const [missed, setMissed] = useState<any[]>([])
  const [logs, setLogs] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    try {
      const [s, m, l] = await Promise.all([
        api<{ settings: MailSettings }>('/api/mail-settings'),
        api<{ items: any[] }>('/api/reminders/missed'),
        api<{ items: any[] }>('/api/reminder-logs', { query: { limit: 100 } }),
      ])
      const st = s.settings || ({} as MailSettings)
      setForm({
        host: st.host || '',
        port: String(st.port || 465),
        security: st.security || 'ssl',
        username: st.username || '',
        password: '',
        from_name: st.from_name || '',
        recipient: st.recipient || '',
        enabled: !!st.enabled,
      })
      setHasPassword(!!st.has_password)
      setMissed(m.items || [])
      setLogs(l.items || [])
    } catch (e: any) {
      notify(e?.message || '读取邮件提醒设置失败', 'err')
    } finally {
      setLoading(false)
    }
  }, [notify])

  useEffect(() => {
    load()
  }, [load])

  const running = reminders?.state === 'running'

  const toggleService = async () => {
    const next = running ? 'paused' : 'running'
    setBusy('service')
    try {
      await api('/api/reminders/service', { body: { state: next } })
      await refreshReminders()
      notify(next === 'running' ? '提醒服务已恢复运行' : '提醒服务已暂停', 'ok')
    } catch (e: any) {
      notify(e?.message || '切换失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const scanNow = async () => {
    setBusy('scan')
    try {
      const r = await api<{ due: number; sent: number; failed: number; missed: number; skipped: number }>('/api/reminders/scan', { method: 'POST' })
      await Promise.all([refreshReminders(), load()])
      notify(`检查完成：应发 ${r.due || 0} 条，已发送 ${r.sent || 0} 条，失败 ${r.failed || 0} 条，错过 ${r.missed || 0} 条`, 'ok')
    } catch (e: any) {
      notify(e?.message || '检查失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const sendMissed = async (logId?: number) => {
    setBusy(logId ? `missed-${logId}` : 'missed-all')
    try {
      const r = await api<{ sent: number; failed: number }>('/api/reminders/missed/send', { body: logId ? { log_id: logId } : {} })
      await Promise.all([refreshReminders(), load()])
      notify(`补发完成：成功 ${r.sent || 0} 条${r.failed ? `，失败 ${r.failed} 条` : ''}`, r.failed ? 'err' : 'ok')
    } catch (e: any) {
      notify(e?.message || '补发失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const dismissMissed = async (logId: number) => {
    setBusy(`dismiss-${logId}`)
    try {
      await api(`/api/reminders/missed/${logId}/dismiss`, { method: 'POST' })
      await Promise.all([refreshReminders(), load()])
      notify('已忽略这条提醒', 'ok')
    } catch (e: any) {
      notify(e?.message || '操作失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const retryLog = async (logId: number) => {
    setBusy(`retry-${logId}`)
    try {
      await api(`/api/reminder-logs/${logId}/retry`, { method: 'POST' })
      await Promise.all([refreshReminders(), load()])
      notify('已重新发送', 'ok')
    } catch (e: any) {
      notify(`重试失败：${e?.message || '未知错误'}`, 'err')
      load()
    } finally {
      setBusy(null)
    }
  }

  const saveSettings = async () => {
    if (!form) return
    setSaving(true)
    try {
      const body: Record<string, any> = {
        host: form.host.trim(),
        port: Number(form.port) || 465,
        security: form.security,
        username: form.username.trim(),
        from_name: form.from_name.trim(),
        recipient: form.recipient.trim(),
        enabled: form.enabled,
      }
      if (form.password) body.password = form.password
      const r = await api<{ settings: MailSettings }>('/api/mail-settings', { method: 'PUT', body })
      setHasPassword(!!r.settings?.has_password)
      setForm({ ...form, password: '' })
      await refreshReminders()
      notify('邮箱设置已保存', 'ok')
    } catch (e: any) {
      notify(e?.message || '保存失败', 'err')
    } finally {
      setSaving(false)
    }
  }

  const sendTest = async () => {
    setBusy('test')
    try {
      await api('/api/reminders/test', { method: 'POST' })
      await Promise.all([refreshReminders(), load()])
      notify('测试邮件已发送，请到收件箱查看', 'ok')
    } catch (e: any) {
      notify(`发送失败：${e?.message || '未知错误'}`, 'err')
      load()
    } finally {
      setBusy(null)
    }
  }

  if (loading) return <Loading large text="正在读取邮件提醒设置…" />

  return (
    <div className="stack" style={{ gap: 14 }}>
      {/* ---- 服务状态 ---- */}
      <div className="card">
        <div className="card-title">
          <span className={cx('dot', !reminders ? '' : running ? 'ok' : 'warn')} />
          <span className="grow">提醒服务：{!reminders ? '状态未知' : running ? '运行中' : '已暂停'}</span>
          <span className="small muted">{!reminders ? '暂时读不到服务状态' : running ? '到点自动检查并发送' : '不会发送任何提醒'}</span>
          {reminders ? (
            <Switch checked={!!running} onChange={toggleService} label="暂停或恢复提醒服务" />
          ) : (
            <button className="btn sm ghost" onClick={() => refreshReminders()}>
              重新读取状态
            </button>
          )}
          <button className="btn sm" onClick={scanNow} disabled={busy === 'scan' || busy === 'service'}>
            <RefreshCw size={13} /> {busy === 'scan' ? '检查中…' : '立即检查'}
          </button>
        </div>

        <div className="kv">
          <dt>上次检查</dt>
          <dd>
            {!reminders ? '未知' : reminders.last_check_at ? `${fmtAgo(reminders.last_check_at)}（${fmtDateTime(reminders.last_check_at)}）` : '尚未检查'}
            {reminders?.check_interval ? <span className="dim"> · 每 {reminders.check_interval} 秒检查一次</span> : null}
          </dd>
          <dt>邮箱</dt>
          <dd>
            {!reminders ? (
              <span className="dim">未知</span>
            ) : reminders.mail_configured ? (
              <>
                <Tag tone="ok">已配置</Tag> <span className="muted">{reminders.recipient ? `收件邮箱 ${reminders.recipient}` : ''}</span>
              </>
            ) : (
              <>
                <Tag tone="warn">未配置</Tag> <span className="muted">填写下面的邮箱设置并启用后，提醒才会发出</span>
              </>
            )}
          </dd>
        </div>

        <div className="grid-3" style={{ marginTop: 14 }}>
          <div className="stat">
            <div className="num">{reminders?.sent_count ?? 0}</div>
            <div className="label">累计发送</div>
          </div>
          <div className="stat">
            <div className="num">{reminders?.failed_count ?? 0}</div>
            <div className="label">发送失败</div>
          </div>
          <div className="stat">
            <div className="num">{reminders?.missed_count ?? 0}</div>
            <div className="label">错过的提醒</div>
          </div>
        </div>

        {running && reminders && !reminders.thread_alive && (
          <div style={{ marginTop: 12 }}>
            <Callout tone="warn" icon={<AlertTriangle size={16} />}>
              提醒服务已设为运行，但后台检查线程没有在工作。重新启动程序后恢复；在此之前可以用“立即检查”手动发送。
            </Callout>
          </div>
        )}
        {reminders?.last_error && (
          <div style={{ marginTop: 12 }}>
            <Callout tone="err">上次发送出错：{reminders.last_error}</Callout>
          </div>
        )}
      </div>

      {/* ---- 错过的提醒 ---- */}
      <div className="card">
        <div className="card-title">
          <Bell size={15} />
          <span className="grow">错过的提醒</span>
          {missed.length > 0 && (
            <button className="btn sm" onClick={() => sendMissed()} disabled={busy === 'missed-all'}>
              <Send size={13} /> {busy === 'missed-all' ? '补发中…' : '全部补发'}
            </button>
          )}
        </div>
        <p className="small muted" style={{ marginTop: -4 }}>
          程序完全退出或关机期间错过的提醒会在下次启动时列在这里，不会重复发送。你可以逐条补发，也可以直接忽略。
        </p>
        {missed.length === 0 ? (
          <Empty title="没有错过的提醒" desc="程序运行期间到点的提醒会直接发送。" />
        ) : (
          <div className="stack" style={{ marginTop: 10 }}>
            {missed.map((m) => (
              <div className="item-row" key={m.id} style={{ alignItems: 'flex-start' }}>
                <div className="grow">
                  <div className="list-title">{m.event_title || '（日程已删除）'}</div>
                  <div className="list-meta">
                    <span>原定发送时间：{fmtDateTime(m.scheduled_at)}</span>
                    <span className="dim">{offsetLabel(Number(m.offset_minutes) || 0)}</span>
                    {m.event?.starts_at && <span className="dim">事项时间：{fmtDateTime(m.event.starts_at)}</span>}
                  </div>
                </div>
                <button className="btn sm" onClick={() => sendMissed(m.id)} disabled={busy === `missed-${m.id}`}>
                  {busy === `missed-${m.id}` ? '发送中…' : '补发'}
                </button>
                <button className="btn sm ghost" onClick={() => dismissMissed(m.id)} disabled={busy === `dismiss-${m.id}`}>
                  忽略
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ---- 邮箱设置 ---- */}
      <div className="card">
        <div className="card-title">
          <Mail size={15} />
          <span className="grow">发信邮箱设置</span>
          <button className="btn sm" onClick={sendTest} disabled={busy === 'test'}>
            <Send size={13} /> {busy === 'test' ? '发送中…' : '发送测试邮件'}
          </button>
        </div>
        {form && (
          <div className="form-grid">
            <Field label="服务器（SMTP）">
              <input className="input" value={form.host} placeholder="smtp.qq.com" onChange={(e) => setForm({ ...form, host: e.target.value })} />
            </Field>
            <Field label="端口">
              <input className="input" value={form.port} inputMode="numeric" placeholder="465" onChange={(e) => setForm({ ...form, port: e.target.value })} />
            </Field>
            <Field label="加密方式">
              <select className="select" value={form.security} onChange={(e) => setForm({ ...form, security: e.target.value })}>
                <option value="ssl">SSL</option>
                <option value="starttls">STARTTLS</option>
                <option value="none">无</option>
              </select>
            </Field>
            <Field label="账号">
              <input className="input" value={form.username} placeholder="你的邮箱地址" onChange={(e) => setForm({ ...form, username: e.target.value })} />
            </Field>
            <Field label="授权码" hint="授权码保存在系统凭据存储中，不会写入数据库，也不会上传。留空则保持原授权码不变。">
              <input
                className="input"
                type="password"
                value={form.password}
                placeholder={hasPassword ? '已保存授权码' : '邮箱设置里生成的授权码'}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
              />
            </Field>
            <Field label="发件人显示名">
              <input className="input" value={form.from_name} placeholder="保研全流程管理" onChange={(e) => setForm({ ...form, from_name: e.target.value })} />
            </Field>
            <Field label="收件邮箱">
              <input className="input" value={form.recipient} placeholder="提醒发送到哪个邮箱" onChange={(e) => setForm({ ...form, recipient: e.target.value })} />
            </Field>
            <Field label="启用邮件提醒">
              <div className="row">
                <Switch checked={form.enabled} onChange={(v) => setForm({ ...form, enabled: v })} label="启用邮件提醒" />
                <span className="small muted">{form.enabled ? '已启用' : '已关闭，不会发送任何邮件'}</span>
              </div>
            </Field>
          </div>
        )}
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn primary" onClick={saveSettings} disabled={saving}>
            {saving ? '保存中…' : '保存设置'}
          </button>
          {hasPassword && <span className="small dim">已保存授权码</span>}
        </div>
        <p className="small dim" style={{ marginTop: 12, marginBottom: 0 }}>
          常用邮箱需在邮箱设置中开启 SMTP 并生成授权码（如 QQ 邮箱 465/SSL，163 邮箱 465/SSL，Gmail 465/SSL）。请填授权码而不是登录密码。
        </p>
      </div>

      {/* ---- 发送记录 ---- */}
      <div className="card">
        <div className="card-title">
          <span className="grow">发送记录</span>
          <span className="small dim">同一事项同一提前量只会发送一次</span>
        </div>
        {logs.length === 0 ? (
          <Empty title="还没有发送记录" desc="提醒发出后，时间、事项和结果会记录在这里。" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>时间</th>
                <th>事项</th>
                <th>提前量</th>
                <th>状态</th>
                <th>尝试次数</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => {
                const st = LOG_STATUS[l.status] || { label: l.status, tone: '' }
                const isTest = Number(l.event_id) === 0
                return (
                  <tr key={l.id}>
                    <td className="nowrap">{fmtDateTime(l.scheduled_at)}</td>
                    <td>
                      <div>{l.event_title || (isTest ? '测试邮件' : '（日程已删除）')}</div>
                      {l.error && <div className="small" style={{ color: 'var(--err)' }}>{l.error}</div>}
                    </td>
                    <td className="nowrap">
                      {isTest ? (
                        <span className="dim">—</span>
                      ) : (
                        <>
                          {l.offset_minutes} 分钟<span className="dim"> · {offsetLabel(Number(l.offset_minutes) || 0)}</span>
                        </>
                      )}
                    </td>
                    <td>
                      <Tag tone={st.tone}>{st.label}</Tag>
                    </td>
                    <td>{l.attempts ?? 0}</td>
                    <td>
                      {l.status === 'failed' ? (
                        <button className="btn sm" onClick={() => retryLog(l.id)} disabled={busy === `retry-${l.id}`}>
                          {busy === `retry-${l.id}` ? '发送中…' : '重试'}
                        </button>
                      ) : (
                        <span className="dim">—</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

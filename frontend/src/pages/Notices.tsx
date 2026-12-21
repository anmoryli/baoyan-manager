import { NoticeReader } from '../components/NoticeReader'
import { usePages } from '../components/Paging'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { AlertTriangle, CalendarPlus, CheckCircle2, ExternalLink, FilePlus2, Plus, RefreshCw, Search, Star, Trash2, X, ArrowLeft, ArrowRight } from 'lucide-react'
import { api } from '../lib/api'
import { openExternal } from '../lib/bridge'
import { countdown, cx, fmtAgo, fmtDateFull, fmtDateTime } from '../lib/format'
import type { Notice, Source } from '../lib/types'
import { Callout, Confirm, Empty, Field, Loading, Modal, Switch, Tabs, Tag, useToast } from '../components/ui'
import { usePanel } from '../components/PdfViewer'
import { RichText } from '../components/Term'
import { useApp } from '../state'
import { AskAiButton } from '../components/AskAiButton'

// ---------------------------------------------------------------- 类型与常量

type Tab = 'list' | 'sources' | 'changes'

type Meta = {
  national: {
    enabled: boolean; checked: number; discovered: number; failed: number; cycles: number
    last_school: string; updated_at: string; topic_updated: string; topic_error: boolean
    directory_error: boolean; total: number; schools: number; last_id: number | null
  }
  regions: string[]
  schools: string[]
  disciplines: string[]
  stages: string[]
  categories: string[]
  statuses: string[]
  years: number[]
  last_refresh: string
}

type Filters = {
  q: string
  region: string
  school: string
  discipline: string
  stage: string
  category: string
  year: string
  status: string
  soon: string
  favorite: boolean
  includeAggregator: boolean
  relevant: boolean
}

const EMPTY_FILTERS: Filters = {
  q: '',
  region: '',
  school: '',
  discipline: '',
  stage: '',
  category: '',
  year: '',
  status: '',
  soon: '',
  favorite: false,
  includeAggregator: false,
  relevant: true,
}

const SOON_OPTIONS = [
  { value: '', label: '不限' },
  { value: '3', label: '3 天内' },
  { value: '7', label: '7 天内' },
  { value: '14', label: '14 天内' },
]

const BATCHES = ['夏令营', '预推免', '正式填报', '复试', '其他']
/** 通知阶段可以直接对应的申请批次；其余阶段让用户自己选。 */
const STAGE_TO_BATCH: Record<string, string> = { 夏令营: '夏令营', 预推免: '预推免', 复试: '复试' }
const STATUS_TONE: Record<string, string> = { 报名中: 'ok', 未开始: 'info', 已截止: '', 未注明: 'warn' }
const KIND_LABEL: Record<string, string> = { grad_school: '研究生院', college: '学院', aggregator: '聚合站' }
const REVISION_FIELD: Record<string, string> = { apply_start: '报名开始', apply_end: '报名截止', deadline_time_note: '截止时间说明', title: '标题' }
const AGGREGATOR_HINT = '仅用于发现，条件与截止请以官方原文为准'

const EMPTY_SOURCE_FORM = {
  id: '',
  name: '',
  school: '',
  college: '',
  kind: 'grad_school',
  region: '',
  list_url: '',
  item_selector: '',
  title_selector: '',
  link_selector: '',
  date_selector: '',
  date_format: '',
  detail_selector: '',
}

type Revision = {
  id: number
  fetched_at: string
  title: string
  diff: string
  changes: Record<string, [unknown, unknown]>
}

type ImpactApp = {
  id: number
  batch: string
  deadline: string | null
  status: string
  school_name: string
  college_name: string
  program_name: string
  new_deadline: string | null
  deadline_changed: boolean
}

type ImpactEvent = {
  id: number
  kind: string
  title: string
  starts_at: string
  new_starts_at?: string
}

type NoticeDetail = Omit<Notice, 'revisions' | 'impact' | 'supersedes' | 'duplicate' | 'linked_applications'> & {
  revisions: Revision[]
  impact: { applications: ImpactApp[]; events: ImpactEvent[] }
  supersedes?: { id: number; title: string; apply_end: string | null; url: string } | null
  duplicate?: { id: number; title: string; url: string } | null
  linked_applications?: { id: number; batch: string; status: string }[]
}

type ChangeItem = { notice: Notice; applications: ImpactApp[]; events: ImpactEvent[] }

type RefreshJob = {
  status?: string
  started_at?: string
  finished_at?: string
  source_ids?: string[] | null
  sources?: number
  new?: number
  updated?: number
  failed_sources?: string[]
  error?: string
}

// ---------------------------------------------------------------- 小工具

function shortUrl(url: string): string {
  return url.replace(/^https?:\/\//, '')
}

function toneOf(tone: string): string | undefined {
  return tone === 'dim' ? undefined : tone
}

function fmtChangeValue(field: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '未注明'
  const s = String(value)
  if (field === 'apply_start' || field === 'apply_end') return fmtDateFull(s)
  return s
}

function changeFlag(n: Notice): string {
  return n.change_flag || (n.supersedes_id ? '延期' : '')
}

// ---------------------------------------------------------------- 列表项

function NoticeRow({
  n,
  selected,
  onOpen,
  onToggleFavorite,
}: {
  n: Notice
  selected: boolean
  onOpen: (id: number) => void
  onToggleFavorite: (n: Notice, e: React.MouseEvent) => void
}) {
  const status = n.apply_status || '未注明'
  const cd = countdown(n.apply_end)
  const flag = changeFlag(n)
  const where = [n.school, n.college, n.program].filter(Boolean).join(' · ')
  return (
    <div
      className={cx('list-item', selected && 'selected')}
      role="button"
      tabIndex={0}
      onClick={() => onOpen(n.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onOpen(n.id)
        }
      }}
    >
      <div className="grow">
        <div className="row" style={{ alignItems: 'flex-start' }}>
          <div className="notice-title grow">{n.title}</div>
          <button
            className="btn icon sm ghost"
            onClick={(e) => onToggleFavorite(n, e)}
            aria-label={n.favorite ? '取消收藏' : '收藏'}
            title={n.favorite ? '取消收藏' : '收藏'}
          >
            <Star size={15} fill={n.favorite ? 'var(--accent)' : 'none'} color={n.favorite ? 'var(--accent)' : 'currentColor'} />
          </button>
        </div>
        <div className="list-meta">
          <span>{where || '未识别到学校'}</span>
          {n.region && <span className="dim">{n.region}</span>}
        </div>
        <div className="list-meta">
          <Tag>{n.category || '通知公告'}</Tag>
          {n.year ? <Tag>申请年度 {n.year}</Tag> : null}
          <Tag tone={STATUS_TONE[status]}>{status}</Tag>
          <span>截止 {n.apply_end ? fmtDateFull(n.apply_end) : '官网未注明'}</span>
          {n.apply_end && <Tag tone={toneOf(cd.tone)}>{cd.text}</Tag>}
          {n.deadline_time_note && <span className="dim">官网未注明时间</span>}
          <span>发布 {n.published_at ? fmtDateFull(n.published_at) : '官网未注明'}</span>
          {flag && (
            <Tag tone="warn">
              <AlertTriangle size={11} />
              {flag}
            </Tag>
          )}
          {n.is_aggregator && (
            <span title={AGGREGATOR_HINT}>
              <Tag outline>聚合站</Tag>
            </span>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- 详情面板

function NoticePanel({
  id,
  onChanged,
  onLibraryChanged,
  onOpen,
}: {
  id: number
  onChanged: () => void
  onLibraryChanged: () => void
  onOpen: (id: number) => void
}) {
  const { push } = useToast()
  const nav = useNavigate()
  const [n, setN] = useState<NoticeDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [batchOpen, setBatchOpen] = useState(false)
  const [batch, setBatch] = useState('其他')
  const [year, setYear] = useState('')
  const [eventOpen, setEventOpen] = useState(false)
  const [kinds, setKinds] = useState<string[]>(['报名开始', '报名截止'])

  const load = useCallback(async () => {
    try {
      const r = await api<{ notice: NoticeDetail }>(`/api/notices/${id}`)
      setN(r.notice)
      setError('')
    } catch (e: any) {
      setError(e?.message || '通知载入失败')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    load()
  }, [load])

  const toggleFavorite = async () => {
    if (!n) return
    setBusy('fav')
    try {
      const r = await api<{ favorite: boolean }>(`/api/notices/${id}/favorite`, { body: { value: !n.favorite } })
      setN({ ...n, favorite: r.favorite })
      push(r.favorite ? '已收藏' : '已取消收藏', 'ok')
      onChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  const createApp = async (pickedBatch: string, pickedYear: string) => {
    setBusy('app')
    try {
      const r = await api<{ application: { id: number } }>(`/api/notices/${id}/create-application`, {
        body: { batch: pickedBatch, year: pickedYear ? Number(pickedYear) : null },
      })
      setBatchOpen(false)
      push('已创建申请，材料清单已按通知预填', 'ok')
      onChanged()
      nav(`/applications/${r.application.id}`)
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  const onCreateClick = () => {
    if (!n) return
    const direct = STAGE_TO_BATCH[n.stage]
    if (direct) {
      createApp(direct, n.year ? String(n.year) : '')
      return
    }
    setBatch(BATCHES.includes(n.stage) ? n.stage : '其他')
    setYear(n.year ? String(n.year) : '')
    setBatchOpen(true)
  }

  const addEvents = async () => {
    if (!kinds.length) {
      push('请选择要加入日程的节点', 'err')
      return
    }
    setBusy('event')
    try {
      const r = await api<{ events: unknown[] }>(`/api/notices/${id}/events`, { body: { kinds } })
      setEventOpen(false)
      push(`已加入 ${r.events.length} 个日程节点`, 'ok')
      onChanged()
      load()
    } catch (e: any) {
      if (e?.data?.code === 'no_dates') push('该通知没有报名起止日期，无法加入日程', 'err')
      else push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  const applyChange = async () => {
    setBusy('sync')
    try {
      const r = await api<{ applications: number; events: number }>(`/api/notices/${id}/apply-change`, { body: {} })
      push(`已同步到 ${r.applications} 个申请、${r.events} 条提醒`, 'ok')
      await load()
      onLibraryChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  if (loading) return <Loading text="正在载入通知…" />
  if (!n) {
    return (
      <Callout tone="err">
        <div className="grow">
          {error || '通知不存在'}
          <div>
            <button className="btn sm" onClick={load}>
              重试
            </button>
          </div>
        </div>
      </Callout>
    )
  }

  const status = n.apply_status || '未注明'
  const cd = countdown(n.apply_end)
  const flag = changeFlag(n)
  const apps = n.impact?.applications || []
  const events = n.impact?.events || []
  const hasImpact = apps.length > 0 || events.length > 0
  const linkBad = !!n.link_status && n.link_status !== 'ok'
  const conditions = n.conditions || []
  const materials = n.materials || []

  return (
    <div className="notice-detail">
      <div className="row wrap" style={{ gap: 6, marginBottom: 12 }}>
        <button className="btn sm" onClick={toggleFavorite} disabled={!!busy}>
          <Star size={13} fill={n.favorite ? 'var(--accent)' : 'none'} color={n.favorite ? 'var(--accent)' : 'currentColor'} />
          {n.favorite ? '取消收藏' : '收藏'}
        </button>
        <button className="btn sm primary" onClick={onCreateClick} disabled={!!busy}>
          <FilePlus2 size={13} /> 创建申请
        </button>
        <button className="btn sm" onClick={() => setEventOpen(true)} disabled={!!busy}>
          <CalendarPlus size={13} /> 加入日程
        </button>
      </div>
      <NoticeReader key={n.id} notice={n}>
        {(flag || hasImpact) && (
          <div style={{ marginBottom: 12 }}>
            <Callout tone="warn" icon={<AlertTriangle size={15} />}>
              <b>{flag ? `官方${flag}` : '官方内容有变动'}</b>
              <div className="small">
                {hasImpact ? `会影响到你的 ${apps.length} 个申请和 ${events.length} 条提醒。` : '请核对报名起止是否有变化。'}
              </div>
            </Callout>
          </div>
        )}

        {n.duplicate && (
          <div style={{ marginBottom: 12 }}>
            <Callout tone="plain">
              这条通知与另一条重复：
              <button className="btn-link" onClick={() => onOpen(n.duplicate!.id)}>
                {n.duplicate.title}
              </button>
            </Callout>
          </div>
        )}

        {n.supersedes && (
          <div style={{ marginBottom: 12 }}>
            <Callout tone="info">
              本通知是对《
              <button className="btn-link" onClick={() => onOpen(n.supersedes!.id)}>
                {n.supersedes.title}
              </button>
              》的延期/调整。
              {n.supersedes.apply_end && <div className="small dim">原通知报名截止：{fmtDateFull(n.supersedes.apply_end)}</div>}
            </Callout>
          </div>
        )}

        {linkBad && (
          <div style={{ marginBottom: 12 }}>
            <Callout tone="warn">上次抓取原文失败，以下为已保存的整理信息。</Callout>
          </div>
        )}

        <div className="card">
          <div className="card-title">基本信息</div>
          <dl className="kv">
            <dt>学校</dt>
            <dd>{n.school || '未识别'}</dd>
            <dt>学院</dt>
            <dd>{n.college || '未注明'}</dd>
            <dt>方向</dt>
            <dd>{n.program || '未注明'}</dd>
            <dt>申请年度</dt>
            <dd>{n.year ? `${n.year} 年` : '未注明'}</dd>
            <dt>通知类别</dt>
            <dd>
              {n.category || '通知公告'}
              {n.stage && n.stage !== n.category ? <span className="dim"> · 阶段：{n.stage}</span> : null}
            </dd>
            <dt>发布时间</dt>
            <dd>{n.published_at ? fmtDateFull(n.published_at) : '官网未注明'}</dd>
            <dt>报名起止</dt>
            <dd>
              {n.apply_start || n.apply_end ? (
                <>
                  {n.apply_start ? fmtDateFull(n.apply_start) : '官网未注明'} 至 {n.apply_end ? fmtDateFull(n.apply_end) : '官网未注明'}
                  {n.deadline_time_note && <div className="small dim">官网未注明具体时间</div>}
                </>
              ) : (
                '官网未注明'
              )}
            </dd>
            <dt>报名状态</dt>
            <dd>
              <span className="row wrap" style={{ gap: 6 }}>
                <Tag tone={STATUS_TONE[status]}>{status}</Tag>
                {n.apply_end && <Tag tone={toneOf(cd.tone)}>{cd.text}</Tag>}
              </span>
            </dd>
            <dt>报名入口</dt>
            <dd>
              {n.entry_url ? (
                <button className="btn-link" onClick={() => openExternal(n.entry_url)}>
                  打开报名入口 <ExternalLink size={11} />
                </button>
              ) : (
                <span className="dim">官网未注明</span>
              )}
            </dd>
            <dt>原文链接</dt>
            <dd>
              <button
                className="btn-link truncate"
                style={{ maxWidth: '100%', display: 'inline-block', verticalAlign: 'bottom' }}
                title={n.url}
                onClick={() => openExternal(n.url)}
              >
                {shortUrl(n.url)}
              </button>
            </dd>
            <dt>抓取时间</dt>
            <dd>{n.fetched_at ? fmtDateTime(n.fetched_at) : '从未'}</dd>
            <dt>链接状态</dt>
            <dd>{linkBad ? <Tag tone="err">已失效</Tag> : <Tag tone="ok">正常</Tag>}</dd>
          </dl>
          {n.is_aggregator && (
            <div className="small dim" style={{ marginTop: 10 }}>
              来自聚合站：{AGGREGATOR_HINT}。
            </div>
          )}
          {n.linked_applications && n.linked_applications.length > 0 && (
            <div className="small muted" style={{ marginTop: 10 }}>
              已据此创建申请：
              {n.linked_applications.map((a, i) => (
                <React.Fragment key={a.id}>
                  {i > 0 && '、'}
                  <button className="btn-link" onClick={() => nav(`/applications/${a.id}`)}>
                    {a.batch}（{a.status}）
                  </button>
                </React.Fragment>
              ))}
            </div>
          )}
        </div>

        <div className="section-title">
          申请条件 <Tag outline>官网明文</Tag>
        </div>
        {conditions.length ? (
          <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
            {conditions.map((c, i) => (
              <li key={i} className="small" style={{ marginBottom: 4 }}>
                <RichText text={c} />
              </li>
            ))}
          </ul>
        ) : (
          <div className="small dim">官网未列明申请条件，请以原文为准。</div>
        )}

        <div className="section-title">材料清单</div>
        {materials.length ? (
          <>
            <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
              {materials.map((m, i) => (
                <li key={i} className="small" style={{ marginBottom: 4 }}>
                  {m}
                </li>
              ))}
            </ul>
            <div className="small dim" style={{ marginTop: 6 }}>
              创建申请时会按这份清单预填材料项。
            </div>
          </>
        ) : (
          <div className="small dim">官网未列明材料清单。</div>
        )}

        {n.revisions?.length > 0 && (
          <>
            <div className="section-title">官方修订记录</div>
            <div>
              {n.revisions.map((r) => (
                <div key={r.id} style={{ padding: '8px 0', borderBottom: '1px solid var(--divider)' }}>
                  <div className="small muted">
                    {fmtDateTime(r.fetched_at)} · {r.diff || '官方原文内容发生变化'}
                  </div>
                  {Object.entries(r.changes || {}).map(([field, pair]) => (
                    <div className="small" key={field}>
                      {REVISION_FIELD[field] || field}：
                      <span className="dim" style={{ textDecoration: 'line-through' }}>
                        {fmtChangeValue(field, pair?.[0])}
                      </span>{' '}
                      → <b>{fmtChangeValue(field, pair?.[1])}</b>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </>
        )}

        <div className="section-title">影响的申请与提醒</div>
        {hasImpact ? (
          <>
            <div className="stack" style={{ gap: 8 }}>
              {apps.map((a) => (
                <div className="small" key={`a${a.id}`}>
                  <div>
                    <b>
                      {a.school_name} · {a.college_name} · {a.program_name}
                    </b>{' '}
                    <Tag>{a.batch}</Tag>
                  </div>
                  <div className="muted">
                    当前截止 {a.deadline ? fmtDateFull(a.deadline) : '未设置'} → 新截止 {a.new_deadline ? fmtDateFull(a.new_deadline) : '官网未注明'}
                  </div>
                </div>
              ))}
              {events.map((e) => (
                <div className="small" key={`e${e.id}`}>
                  <div>
                    <b>{e.title}</b> <Tag>{e.kind}</Tag>
                  </div>
                  <div className="muted">
                    {fmtDateTime(e.starts_at)} → {e.new_starts_at ? fmtDateTime(e.new_starts_at) : '官网未注明'}
                  </div>
                </div>
              ))}
            </div>
            <button className="btn sm primary" style={{ marginTop: 10 }} onClick={applyChange} disabled={!!busy || !n.apply_end}>
              {busy === 'sync' ? '正在同步…' : '同步到我的申请与提醒'}
            </button>
            {!n.apply_end && <div className="small dim" style={{ marginTop: 6 }}>该通知没有可同步的截止日期。</div>}
          </>
        ) : (
          <div className="small dim">暂时没有关联的申请或提醒。创建申请后，官方改期会在这里提示。</div>
        )}

      </NoticeReader>
      <Modal
        open={batchOpen}
        title="创建申请"
        onClose={() => setBatchOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setBatchOpen(false)}>
              取消
            </button>
            <button className="btn primary" onClick={() => createApp(batch, year)} disabled={!!busy}>
              创建
            </button>
          </>
        }
      >
        <div className="stack">
          <div className="small muted">这条通知的阶段无法直接对应批次，请选择要归入的批次。</div>
          <Field label="申请批次">
            <select className="select" value={batch} onChange={(e) => setBatch(e.target.value)}>
              {BATCHES.map((b) => (
                <option key={b} value={b}>
                  {b}
                </option>
              ))}
            </select>
          </Field>
          <Field label="申请年度" hint="留空则沿用通知里的年度。">
            <input
              className="input"
              inputMode="numeric"
              value={year}
              onChange={(e) => setYear(e.target.value.replace(/[^\d]/g, '').slice(0, 4))}
              placeholder={n.year ? String(n.year) : '如 2026'}
            />
          </Field>
        </div>
      </Modal>

      <Modal
        open={eventOpen}
        title="加入日程"
        onClose={() => setEventOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setEventOpen(false)}>
              取消
            </button>
            <button className="btn primary" onClick={addEvents} disabled={!!busy}>
              加入
            </button>
          </>
        }
      >
        <div className="stack">
          <div className="small muted">节点会标为院方时间，并按默认提醒提前通知你。</div>
          {(['报名开始', '报名截止'] as const).map((k) => {
            const date = k === '报名开始' ? n.apply_start : n.apply_end
            return (
              <label className="checkbox" key={k}>
                <input
                  type="checkbox"
                  checked={kinds.includes(k)}
                  onChange={() => setKinds((ks) => (ks.includes(k) ? ks.filter((x) => x !== k) : [...ks, k]))}
                />
                {k}
                <span className="small dim">{date ? fmtDateFull(date) : '官网未注明'}</span>
              </label>
            )
          })}
        </div>
      </Modal>
    </div>
  )
}

// ---------------------------------------------------------------- 数据源

function SourcesTab({ onRefreshed }: { onRefreshed: () => void }) {
  const { push } = useToast()
  const [items, setItems] = useState<Source[]>([])
  const [job, setJob] = useState<RefreshJob>({})
  const [lastRefresh, setLastRefresh] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [summary, setSummary] = useState<RefreshJob | null>(null)
  const [addOpen, setAddOpen] = useState(false)
  const [form, setForm] = useState(EMPTY_SOURCE_FORM)
  const [deleting, setDeleting] = useState<Source | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const prevStatus = useRef('')

  const load = useCallback(async () => {
    try {
      const r = await api<{ items: Source[]; refresh_job: RefreshJob; last_refresh: string }>('/api/sources')
      setItems(r.items || [])
      setJob(r.refresh_job || {})
      setLastRefresh(r.last_refresh || '')
      setError('')
    } catch (e: any) {
      setError(e?.message || '数据源载入失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const running = job.status === 'running'

  // 刷新在后台线程进行：每 2 秒查询一次进度。
  useEffect(() => {
    if (!running) return
    let cancelled = false
    const t = setInterval(async () => {
      try {
        const r = await api<{ job: RefreshJob; last_refresh: string }>('/api/sources/refresh/status')
        if (cancelled) return
        setJob(r.job || {})
        setLastRefresh(r.last_refresh || '')
      } catch {
        /* 轮询失败时保持现状，下一次再试 */
      }
    }, 2000)
    return () => {
      cancelled = true
      clearInterval(t)
    }
  }, [running])

  useEffect(() => {
    if (!running) return
    setNow(Date.now())
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [running])

  useEffect(() => {
    const status = job.status || ''
    if (prevStatus.current === 'running' && status && status !== 'running') {
      setSummary(job)
      load()
      onRefreshed()
      if (status === 'error') push(`刷新失败：${job.error || '未知错误'}`, 'err')
      else push(`刷新完成：新增 ${job.new ?? 0} 条，更新 ${job.updated ?? 0} 条`, 'ok')
    }
    prevStatus.current = status
  }, [job, load, onRefreshed, push])

  const elapsed = useMemo(() => {
    const t0 = job.started_at ? new Date(job.started_at).getTime() : NaN
    return Number.isFinite(t0) ? Math.max(0, Math.round((now - t0) / 1000)) : 0
  }, [job.started_at, now])

  const startRefresh = async (sourceIds?: string[]) => {
    setBusy(sourceIds ? sourceIds[0] : 'all')
    try {
      const r = await api<{ job: RefreshJob }>('/api/sources/refresh', { body: sourceIds ? { source_ids: sourceIds } : {} })
      setJob(r.job || { status: 'running' })
      setSummary(null)
    } catch (e: any) {
      if (e?.data?.code === 'running') push('已有刷新任务在进行中', 'err')
      else push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  const toggle = async (s: Source, enabled: boolean) => {
    setItems((list) => list.map((x) => (x.id === s.id ? { ...x, enabled } : x)))
    try {
      await api(`/api/sources/${encodeURIComponent(s.id)}`, { method: 'PATCH', body: { enabled } })
    } catch (e: any) {
      push(e.message, 'err')
      load()
    }
  }

  const remove = async () => {
    if (!deleting) return
    const s = deleting
    setDeleting(null)
    try {
      await api(`/api/sources/${encodeURIComponent(s.id)}`, { method: 'DELETE' })
      push('数据源已删除', 'ok')
      load()
    } catch (e: any) {
      push(e.message, 'err')
    }
  }

  const submitSource = async () => {
    const id = form.id.trim()
    if (!/^[A-Za-z0-9_]+$/.test(id)) {
      push('编号只能使用英文字母、数字和下划线', 'err')
      return
    }
    if (!form.name.trim() || !form.list_url.trim()) {
      push('名称和列表页地址不能为空', 'err')
      return
    }
    setBusy('add')
    try {
      const body: Record<string, string> = { id, name: form.name.trim(), kind: form.kind, list_url: form.list_url.trim() }
      for (const k of ['school', 'college', 'region', 'item_selector', 'title_selector', 'link_selector', 'date_selector', 'date_format', 'detail_selector'] as const) {
        if (form[k].trim()) body[k] = form[k].trim()
      }
      await api('/api/sources', { body })
      push('数据源已添加', 'ok')
      setAddOpen(false)
      setForm(EMPTY_SOURCE_FORM)
      load()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setBusy('')
    }
  }

  const failedNames = (summary?.failed_sources || []).map((id) => items.find((s) => s.id === id)?.name || id)

  const sourcesPage = usePages(items)
  if (loading) return <Loading text="正在载入数据源…" />

  return (
    <div>
      <div className="row wrap" style={{ marginBottom: 12 }}>
        <div className="grow">
          <div className="small muted">
            上次刷新：{lastRefresh ? `${fmtAgo(lastRefresh)}（${fmtDateTime(lastRefresh)}）` : '从未'}
          </div>
        </div>
        <button className="btn" onClick={() => setAddOpen(true)}>
          <Plus size={14} /> 添加数据源
        </button>
        <button className="btn primary" onClick={() => startRefresh()} disabled={running || busy === 'all'}>
          <RefreshCw size={14} /> {running ? '正在刷新…' : '立即刷新全部'}
        </button>
      </div>

      <div style={{ marginBottom: 12 }}>
        <Callout tone="info">
          通知来自各高校研究生院与学院官网。聚合站只用于发现，招生条件、材料要求和截止时间以官方原文为准。断网或官网改版时，仍可查看已入库的缓存。
        </Callout>
      </div>

      {error && (
        <div style={{ marginBottom: 12 }}>
          <Callout tone="err" action={<button className="btn sm" onClick={load}>重试</button>}>
            {error}
          </Callout>
        </div>
      )}

      {running && (
        <div style={{ marginBottom: 12 }}>
          <Callout tone="plain" icon={<span className="spinner" />}>
            <div>
              正在刷新{job.source_ids?.length ? ` ${job.source_ids.length} 个数据源` : '全部启用的数据源'}…已用时 {elapsed} 秒
            </div>
            <div className="small dim">刷新在后台进行，期间可以继续浏览其他页面。</div>
          </Callout>
        </div>
      )}

      {!running && summary && (
        <div style={{ marginBottom: 12 }}>
          <Callout tone={summary.status === 'error' ? 'err' : failedNames.length ? 'warn' : 'ok'} icon={<CheckCircle2 size={15} />}>
            {summary.status === 'error' ? (
              <div>刷新失败：{summary.error || '未知错误'}</div>
            ) : (
              <>
                <div>
                  刷新完成：共检查 {summary.sources ?? 0} 个数据源，新增 {summary.new ?? 0} 条，更新 {summary.updated ?? 0} 条。
                </div>
                {failedNames.length > 0 && <div className="small">失败的数据源：{failedNames.join('、')}</div>}
              </>
            )}
          </Callout>
        </div>
      )}

      {sourcesPage.controls}
      <div style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead>
            <tr>
              <th>名称</th>
              <th>类型</th>
              <th>地区</th>
              <th>栏目地址</th>
              <th>最后成功更新</th>
              <th>状态</th>
              <th>条目 / 已入库</th>
              <th>启用</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {sourcesPage.rows.map((s) => (
              <tr key={s.id}>
                <td>
                  <div style={{ fontWeight: 700 }}>{s.name}</div>
                  <div className="small dim">{[s.school, s.college].filter(Boolean).join(' · ') || '—'}</div>
                </td>
                <td>
                  <Tag tone={s.kind === 'aggregator' ? 'accent' : undefined}>{KIND_LABEL[s.kind] || s.kind}</Tag>
                </td>
                <td className="nowrap">{s.region || '—'}</td>
                <td>
                  <button
                    className="btn-link truncate"
                    style={{ maxWidth: 200, display: 'inline-block', verticalAlign: 'bottom' }}
                    title={s.list_url}
                    onClick={() => openExternal(s.list_url)}
                  >
                    {shortUrl(s.list_url)}
                  </button>
                </td>
                <td className="nowrap">{fmtAgo(s.last_success_at)}</td>
                <td title={s.last_error || undefined}>
                  {s.last_status === 'ok' ? (
                    <Tag tone="ok">正常</Tag>
                  ) : s.last_status === 'error' ? (
                    <Tag tone="err">抓取失败</Tag>
                  ) : (
                    <Tag>未抓取</Tag>
                  )}
                </td>
                <td className="nowrap">
                  {s.item_count ?? 0} / {s.notice_count ?? 0}
                </td>
                <td>
                  <Switch checked={!!s.enabled} onChange={(v) => toggle(s, v)} label={`启用 ${s.name}`} />
                </td>
                <td className="nowrap">
                  <div className="row" style={{ gap: 4 }}>
                    <button className="btn icon sm" title="刷新这个数据源" onClick={() => startRefresh([s.id])} disabled={running || busy === s.id}>
                      <RefreshCw size={13} />
                    </button>
                    {!s.is_builtin && (
                      <button className="btn icon sm danger" title="删除" onClick={() => setDeleting(s)}>
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr>
                <td colSpan={9} className="dim">
                  还没有数据源。
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={addOpen}
        title="添加数据源"
        wide
        onClose={() => setAddOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setAddOpen(false)}>
              取消
            </button>
            <button className="btn primary" onClick={submitSource} disabled={busy === 'add'}>
              {busy === 'add' ? '正在添加…' : '添加'}
            </button>
          </>
        }
      >
        <div className="form-grid">
          <Field label="编号" hint="英文、数字和下划线，例如 pku_cs">
            <input className="input" value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} placeholder="pku_cs" />
          </Field>
          <Field label="名称">
            <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="北京大学信息科学技术学院 · 推免通知" />
          </Field>
          <Field label="学校">
            <input className="input" value={form.school} onChange={(e) => setForm({ ...form, school: e.target.value })} placeholder="北京大学" />
          </Field>
          <Field label="学院">
            <input className="input" value={form.college} onChange={(e) => setForm({ ...form, college: e.target.value })} placeholder="信息科学技术学院" />
          </Field>
          <Field label="类型">
            <select className="select" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              <option value="grad_school">研究生院</option>
              <option value="college">学院</option>
              <option value="aggregator">聚合站</option>
            </select>
          </Field>
          <Field label="地区">
            <input className="input" value={form.region} onChange={(e) => setForm({ ...form, region: e.target.value })} placeholder="北京" />
          </Field>
          <Field label="列表页地址" full hint="通知列表所在的网页地址。">
            <input className="input" value={form.list_url} onChange={(e) => setForm({ ...form, list_url: e.target.value })} placeholder="https://..." />
          </Field>
          <Field label="条目选择器" hint="CSS 选择器，匹配列表里的每一条通知。留空则取页面上全部链接。">
            <input className="input mono" value={form.item_selector} onChange={(e) => setForm({ ...form, item_selector: e.target.value })} placeholder="ul.news-list > li" />
          </Field>
          <Field label="标题选择器" hint="在条目内定位标题；留空则取链接文字。">
            <input className="input mono" value={form.title_selector} onChange={(e) => setForm({ ...form, title_selector: e.target.value })} placeholder="a" />
          </Field>
          <Field label="链接选择器" hint="在条目内定位链接；留空则取条目里的第一个链接。">
            <input className="input mono" value={form.link_selector} onChange={(e) => setForm({ ...form, link_selector: e.target.value })} placeholder="a" />
          </Field>
          <Field label="日期选择器" hint="在条目内定位发布日期。">
            <input className="input mono" value={form.date_selector} onChange={(e) => setForm({ ...form, date_selector: e.target.value })} placeholder="span.date" />
          </Field>
          <Field label="日期格式" hint="如 %Y-%m-%d；留空则自动识别。">
            <input className="input mono" value={form.date_format} onChange={(e) => setForm({ ...form, date_format: e.target.value })} placeholder="%Y-%m-%d" />
          </Field>
          <Field label="详情页正文选择器" hint="详情页里正文所在的元素；留空则取整页文字。">
            <input className="input mono" value={form.detail_selector} onChange={(e) => setForm({ ...form, detail_selector: e.target.value })} placeholder="div.v_news_content" />
          </Field>
        </div>
      </Modal>

      <Confirm
        open={!!deleting}
        title="删除数据源"
        danger
        confirmText="删除"
        message={`删除「${deleting?.name || ''}」后，已入库的通知会保留，但不再更新。`}
        onConfirm={remove}
        onCancel={() => setDeleting(null)}
      />
    </div>
  )
}

// ---------------------------------------------------------------- 官方变动

function ChangesTab({
  items,
  loading,
  onOpen,
  onSynced,
}: {
  items: ChangeItem[]
  loading: boolean
  onOpen: (id: number) => void
  onSynced: () => void
}) {
  const { push } = useToast()
  const [busy, setBusy] = useState(0)

  const sync = async (id: number) => {
    setBusy(id)
    try {
      const r = await api<{ applications: number; events: number }>(`/api/notices/${id}/apply-change`, { body: {} })
      push(`已同步到 ${r.applications} 个申请、${r.events} 条提醒`, 'ok')
      onSynced()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setBusy(0)
    }
  }

  const changesPage = usePages(items)
  if (loading) return <Loading text="正在查询官方变动…" />
  if (!items.length) {
    return <Empty title="暂时没有官方变动" desc="当官网更新报名时间或发布延期通知时，这里会列出受影响的申请和提醒。" />
  }

  return (
    <div className="stack">
      {changesPage.controls}
      {changesPage.rows.map((c) => {
        const n = c.notice
        const flag = changeFlag(n)
        const hasImpact = c.applications.length > 0 || c.events.length > 0
        return (
          <div className="card" key={n.id}>
            <div className="row" style={{ alignItems: 'flex-start' }}>
              <div className="grow">
                <button className="btn-link" style={{ textAlign: 'left', fontWeight: 700 }} onClick={() => onOpen(n.id)}>
                  {n.title}
                </button>
                <div className="list-meta">
                  <span>{[n.school, n.college].filter(Boolean).join(' · ') || '未识别到学校'}</span>
                  {flag && (
                    <Tag tone="warn">
                      <AlertTriangle size={11} />
                      {flag}
                    </Tag>
                  )}
                  {n.apply_end && <span>新截止 {fmtDateFull(n.apply_end)}</span>}
                  <span>抓取 {fmtAgo(n.fetched_at)}</span>
                </div>
              </div>
              <button className="btn sm" onClick={() => onOpen(n.id)}>
                查看通知
              </button>
            </div>

            {hasImpact ? (
              <>
                <div className="divider" />
                <div className="small muted" style={{ marginBottom: 6 }}>
                  影响 {c.applications.length} 个申请、{c.events.length} 条提醒
                </div>
                <div className="stack" style={{ gap: 6 }}>
                  {c.applications.map((a) => (
                    <div className="small" key={`a${a.id}`}>
                      <b>
                        {a.school_name} · {a.college_name} · {a.program_name}
                      </b>{' '}
                      <Tag>{a.batch}</Tag>
                      <div className="muted">
                        当前截止 {a.deadline ? fmtDateFull(a.deadline) : '未设置'} → 新截止 {a.new_deadline ? fmtDateFull(a.new_deadline) : '官网未注明'}
                      </div>
                    </div>
                  ))}
                  {c.events.map((e) => (
                    <div className="small" key={`e${e.id}`}>
                      <b>{e.title}</b> <Tag>{e.kind}</Tag>
                      <div className="muted">
                        {fmtDateTime(e.starts_at)} → {e.new_starts_at ? fmtDateTime(e.new_starts_at) : '官网未注明'}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div className="small dim" style={{ marginTop: 8 }}>
                这条变动还没有关联到你的申请或提醒。
              </div>
            )}

            <button
              className="btn sm primary"
              style={{ marginTop: 10 }}
              onClick={() => sync(n.id)}
              disabled={busy === n.id || !hasImpact || !n.apply_end}
              title={!hasImpact ? '没有可同步的申请或提醒' : !n.apply_end ? '该通知没有可同步的截止日期' : undefined}
            >
              {busy === n.id ? '正在同步…' : '同步到我的申请与提醒'}
            </button>
          </div>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------- 页面

export default function Notices() {
  const [params] = useSearchParams()
  const { open: openPanel, close: closePanel, panel } = usePanel()
  const { refreshHome } = useApp()
  const { push } = useToast()

  const [tab, setTab] = useState<Tab>('list')
  const [sourcesVisited, setSourcesVisited] = useState(false)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [filters, setFilters] = useState<Filters>(() => ({ ...EMPTY_FILTERS, favorite: params.get('favorite') === '1' }))
  const [qInput, setQInput] = useState('')
  const [items, setItems] = useState<Notice[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(30)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<number | null>(null)
  const [changes, setChanges] = useState<ChangeItem[]>([])
  const [changesLoading, setChangesLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const [changesTick, setChangesTick] = useState(0)
  const [metaTick, setMetaTick] = useState(0)
  const libraryVersion = useRef('')
  const shownKey = useRef('')
  const changesShown = useRef(false)

  const reloadList = useCallback(() => setTick((t) => t + 1), [])
  const reloadChanges = useCallback(() => setChangesTick((t) => t + 1), [])
  const reloadMeta = useCallback(() => setMetaTick((t) => t + 1), [])
  const notifyList = useCallback(() => {
    reloadList()
    refreshHome()
  }, [reloadList, refreshHome])
  const notify = useCallback(() => {
    reloadList()
    reloadChanges()
    refreshHome()
  }, [reloadList, reloadChanges, refreshHome])
  const notifyLibrary = useCallback(() => {
    reloadList()
    reloadChanges()
    reloadMeta()
    refreshHome()
  }, [reloadList, reloadChanges, reloadMeta, refreshHome])

  // 关键词输入做 300 毫秒防抖，避免每敲一个字都查询一次。
  useEffect(() => {
    const t = setTimeout(() => {
      setFilters((f) => (f.q === qInput ? f : { ...f, q: qInput }))
    }, 300)
    return () => clearTimeout(t)
  }, [qInput])

  useEffect(() => { setPage(1) }, [filters])

  const query = useMemo(
    () => ({
      q: filters.q || undefined,
      region: filters.region || undefined,
      school: filters.school || undefined,
      discipline: filters.discipline || undefined,
      stage: filters.stage || undefined,
      category: filters.category || undefined,
      year: filters.year || undefined,
      status: filters.status || undefined,
      soon: filters.soon || undefined,
      favorite: filters.favorite ? 1 : undefined,
      include_aggregator: filters.includeAggregator ? 1 : undefined,
      relevant: filters.relevant ? 1 : 0,
      page,
      per_page: perPage,
    }),
    [filters, page, perPage]
  )

  useEffect(() => {
    let cancelled = false
    const key = JSON.stringify(query)
    // 只有筛选条件变化时才显示加载态；收藏、同步之后的刷新不打断列表。
    if (shownKey.current !== key) setLoading(true)
    api<{ items: Notice[]; total: number; page: number }>('/api/notices', { query })
      .then((r) => {
        if (cancelled) return
        setItems(r.items || [])
        setTotal(r.total ?? 0)
        setPage(r.page)
        setError('')
        shownKey.current = key
      })
      .catch((e: any) => {
        if (cancelled) return
        setError(e?.message || '通知查询失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [query, tick])

  useEffect(() => {
    let cancelled = false
    api<Meta>('/api/notices/meta')
      .then((r) => {
        if (cancelled) return
        setMeta(r)
        // 保留当前筛选条件和页码，后台有新公告或官网刷新完成再重查列表。
        const version = [r.last_refresh, r.national?.last_id, r.national?.total, r.national?.topic_updated].join('|')
        if (libraryVersion.current && libraryVersion.current !== version) {
          reloadList()
          reloadChanges()
        }
        libraryVersion.current = version
      })
      .catch(() => {
        /* 筛选项载入失败不阻塞列表 */
      })
    return () => {
      cancelled = true
    }
  }, [metaTick, reloadList, reloadChanges])

  useEffect(() => {
    const update = () => { if (!document.hidden) reloadMeta() }
    const timer = window.setInterval(update, 15000)
    document.addEventListener('visibilitychange', update)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', update)
    }
  }, [reloadMeta])

  useEffect(() => {
    let cancelled = false
    // 只有首次载入才显示加载态；同步之后的刷新直接替换内容。
    if (!changesShown.current) setChangesLoading(true)
    api<{ items: ChangeItem[] }>('/api/notices/changes')
      .then((r) => {
        if (!cancelled) setChanges(r.items || [])
        changesShown.current = true
      })
      .catch(() => {
        if (!cancelled) setChanges([])
      })
      .finally(() => {
        if (!cancelled) setChangesLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [changesTick])

  // 数据源页签打开后保持挂载；每次打开“官方变动”都重新查询一次。
  useEffect(() => {
    if (tab === 'sources') setSourcesVisited(true)
    if (tab === 'changes') reloadChanges()
  }, [tab, reloadChanges])

  const openRef = useRef<(id: number) => void>(() => {})
  const openNotice = useCallback(
    (id: number) => {
      setSelected(id)
      openPanel(
        '通知详情',
        <NoticePanel id={id} onChanged={notifyList} onLibraryChanged={notify} onOpen={(nid) => openRef.current(nid)} />,
        `notice-${id}`
      )
    },
    [openPanel, notifyList, notify]
  )
  useEffect(() => {
    openRef.current = openNotice
  }, [openNotice])

  // 链接里带 notice=<id> 时直接打开详情。
  const noticeParam = params.get('notice')
  useEffect(() => {
    const id = Number(noticeParam)
    if (Number.isFinite(id) && id > 0) openNotice(id)
  }, [noticeParam, openNotice])

  // 面板关闭后取消列表里的高亮；只在“打开过再关闭”时清除，避免覆盖刚选中的项。
  const hadPanel = useRef(false)
  useEffect(() => {
    if (panel) hadPanel.current = true
    else if (hadPanel.current) {
      hadPanel.current = false
      setSelected(null)
    }
  }, [panel])

  useEffect(() => () => closePanel(), [closePanel])

  const toggleFavorite = async (n: Notice, e: React.MouseEvent) => {
    e.stopPropagation()
    const value = !n.favorite
    setItems((list) => list.map((x) => (x.id === n.id ? { ...x, favorite: value } : x)))
    try {
      await api(`/api/notices/${n.id}/favorite`, { body: { value } })
      notifyList()
    } catch (err: any) {
      push(err.message, 'err')
      reloadList()
    }
  }

  const setFilter = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }))
  const active = !!(filters.q || filters.region || filters.school || filters.discipline || filters.stage || filters.category || filters.year || filters.status || filters.soon || filters.favorite || filters.includeAggregator)
  const clearFilters = () => {
    setQInput('')
    setFilters(EMPTY_FILTERS)
  }

  const select = (key: keyof Filters, label: string, options: { value: string; label: string }[]) => (
    <select className="select" value={filters[key] as string} aria-label={label} onChange={(e) => setFilter({ [key]: e.target.value } as Partial<Filters>)}>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  )
  const opts = (list: (string | number)[] | undefined, all: string) => [{ value: '', label: all }, ...(list || []).map((v) => ({ value: String(v), label: String(v) }))]

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>保研通知</h1>
          <div className="page-desc">持续更新研招网和学校官网通知，报名条件、材料和截止时间以原文为准。</div>
        </div>
        <div className="page-actions">
          <AskAiButton
            question={selected ? '请分析当前通知的报名节点、申请条件和材料清单，并结合我的档案说明还需核实什么。' : '请结合我的档案和本机通知，告诉我近期有哪些值得关注的报名机会。'}
            context={{ page: 'notices', ...(selected ? { notice_id: selected } : {}) }}
            label={selected ? '分析当前通知' : '问 AI'}
          />
          {meta?.last_refresh && <span className="small dim nowrap">官网刷新 {fmtAgo(meta.last_refresh)}</span>}
        </div>
      </div>

      {meta?.national && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="row" style={{ gap: 12, flexWrap: 'wrap' }}>
            <strong>全国采集</strong>
            <Tag tone={meta.national.enabled ? 'ok' : undefined}>{meta.national.enabled ? '自动更新' : '已暂停'}</Tag>
            <span>研招网已检查 <b>{meta.national.checked}</b> 家，已发现 {meta.national.discovered} 家招生单位</span>
            <span className="grow" />
            <span>本机已有 <b>{meta.national.schools}</b> 所高校的通知</span>
          </div>
          <div className="small muted" style={{ marginTop: 8 }}>
            {meta.national.last_school ? '最近检查 ' + meta.national.last_school + ' · ' + fmtAgo(meta.national.updated_at) : '等待首次检查'}
            {' · 已轮查 '}{meta.national.cycles} 轮
            {' · 推免专栏 '}{meta.national.topic_updated ? fmtAgo(meta.national.topic_updated) : '等待刷新'}
            {meta.national.failed > 0 && <span style={{ color: 'var(--err)' }}> · {meta.national.failed} 家访问失败，稍后重试</span>}
            {meta.national.directory_error && ' · 招生单位目录等待重试'}
            {meta.national.topic_error && ' · 推免专栏等待重试'}
          </div>
        </div>
      )}

      <Tabs
        tabs={[
          { key: 'list' as Tab, label: '通知列表' },
          { key: 'sources' as Tab, label: '数据源' },
          { key: 'changes' as Tab, label: '官方变动', count: changes.length },
        ]}
        value={tab}
        onChange={setTab}
      />

      {tab === 'list' && (
        <div>
          <div className="filter-bar">
            <div className="row" style={{ flex: '1 1 220px', minWidth: 200, gap: 6 }}>
              <Search size={15} className="dim" style={{ flex: '0 0 auto' }} />
              <input
                className="input grow"
                type="search" placeholder="搜索标题、学校、学院或正文"
                value={qInput}
                onChange={(e) => setQInput(e.target.value)}
                aria-label="关键词"
              />
            </div>
            {select('region', '地区', opts(meta?.regions, '全部地区'))}
            {select('school', '学校', opts(meta?.schools, '全部学校'))}
            {select('discipline', '学科', opts(meta?.disciplines, '全部学科'))}
            {select('stage', '阶段', opts(meta?.stages, '全部阶段'))}
            {select('category', '类别', opts(meta?.categories, '全部类别'))}
            {select('year', '申请年度', opts(meta?.years, '全部年度'))}
            {select('status', '报名状态', opts(meta?.statuses, '全部状态'))}
            {select('soon', '临近截止', SOON_OPTIONS)}
            <label className="checkbox" title="通知栏里常混有统考、博士招生等无关公告，取消勾选可查看全部">
              <input type="checkbox" checked={filters.relevant} onChange={(e) => setFilter({ relevant: e.target.checked })} />
              只看保研相关
            </label>
            <label className="checkbox">
              <input type="checkbox" checked={filters.favorite} onChange={(e) => setFilter({ favorite: e.target.checked })} />
              只看收藏
            </label>
            <label className="checkbox" title={AGGREGATOR_HINT}>
              <input type="checkbox" checked={filters.includeAggregator} onChange={(e) => setFilter({ includeAggregator: e.target.checked })} />
              含聚合站
            </label>
          </div>

          <div className="row" style={{ marginBottom: 10 }}>
            <span className="small muted">{loading ? '正在查询…' : `共 ${total} 条通知`}</span>
            {active && (
              <button className="btn sm ghost" onClick={clearFilters}>
                <X size={13} /> 清空筛选
              </button>
            )}
            <span className="grow" />
            {!filters.includeAggregator && <span className="small dim">已隐藏聚合站通知</span>}
            <label className="small dim">每页
              <select className="select sm" value={perPage} onChange={e => {setPerPage(Number(e.target.value));setPage(1)}}>
                {[20,30,50,100].map(n => <option key={n} value={n}>{n} 条</option>)}
              </select>
            </label>
          </div>

          {error && (
            <div style={{ marginBottom: 12 }}>
              <Callout tone="err" action={<button className="btn sm" onClick={reloadList}>重试</button>}>
                {error}
              </Callout>
            </div>
          )}

          {loading && items.length === 0 ? (
            <Loading text="正在查询通知…" />
          ) : items.length === 0 ? (
            <Empty
              title={active ? '没有符合条件的通知' : '通知库还是空的'}
              desc={
                active
                  ? '试试放宽筛选条件；也可以清空筛选后重新查看。'
                  : '通知来自各高校研究生院与学院官网。到“数据源”刷新之后，通知会自动入库。'
              }
              action={
                <div className="row" style={{ justifyContent: 'center' }}>
                  {active && (
                    <button className="btn" onClick={clearFilters}>
                      清空筛选
                    </button>
                  )}
                  <button className="btn primary" onClick={() => setTab('sources')}>
                    <RefreshCw size={13} /> 前往数据源刷新
                  </button>
                </div>
              }
            />
          ) : (
            <div className="stack">
              {items.map((n) => (
                <NoticeRow key={n.id} n={n} selected={selected === n.id} onOpen={openNotice} onToggleFavorite={toggleFavorite} />
              ))}
            </div>
          )}
          {total > perPage && <div className="row" style={{justifyContent:'center',marginTop:18,gap:10}}>
            <button className="btn sm" disabled={page<=1} onClick={()=>setPage(p=>p-1)}><ArrowLeft size={14}/>上一页</button>
            <span className="small muted">第 <input aria-label="跳至页码" className="input sm" type="number" min={1} max={Math.ceil(total/perPage)} key={page} defaultValue={page} style={{width:72}} onKeyDown={e=>{if(e.key==="Enter") e.currentTarget.blur()}} onBlur={e=>setPage(Math.max(1,Math.min(Math.ceil(total/perPage),Math.trunc(Number(e.target.value)) || 1)))}/> / {Math.ceil(total/perPage)} 页 · 共 {total} 条</span>
            <button className="btn sm" disabled={page>=Math.ceil(total/perPage)} onClick={()=>setPage(p=>p+1)}>下一页<ArrowRight size={14}/></button>
          </div>}
        </div>
      )}

      {/* 数据源页签打开后保持挂载：刷新在后台进行，切回列表时仍能收到完成通知。 */}
      <div style={{ display: tab === 'sources' ? undefined : 'none' }}>{sourcesVisited && <SourcesTab onRefreshed={notifyLibrary} />}</div>

      {tab === 'changes' && <ChangesTab items={changes} loading={changesLoading} onOpen={openNotice} onSynced={notify} />}
    </div>
  )
}

import GrowthSummary from '../components/GrowthSummary'
import { ResizeHandle } from '../components/ResizeHandle'
import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bookmark, FolderOpen, Layers, AlertTriangle, ArrowRight, Bell, Calendar, CheckCircle2, ChevronDown, ChevronRight, Compass, ExternalLink, FileWarning, Plus, Trash2, User, X } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import { openExternal } from '../lib/bridge'
import type { NextCard, Stage, Task } from '../lib/types'
import { countdown, cx, fmtAgo, fmtDate, friendlyDay, parseDate, weekday } from '../lib/format'
import { Callout, Empty, Loading, Modal, useToast } from '../components/ui'
import { Term } from '../components/Term'
import { AskAiButton } from '../components/AskAiButton'

const KIND_ICON: Record<string, React.ReactNode> = {
  onboarding: <User size={18} />,
  deadline_missing: <FileWarning size={18} />,
  deadline: <Calendar size={18} />,
  change: <AlertTriangle size={18} />,
  task: <CheckCircle2 size={18} />,
  explore: <Compass size={18} />,
}

export default function Home() {
  const { home, refreshHome, refreshAll, profileMap, reminders } = useApp()
  const nav = useNavigate()
  const toast = useToast()
  const [stages, setStages] = useState<Stage[]>([])
  const [loading, setLoading] = useState(true)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [skipped, setSkipped] = useState<string[]>([])
  const [showSkipped, setShowSkipped] = useState(false)
  const [adding, setAdding] = useState<string | null>(null)
  const [newTitle, setNewTitle] = useState('')
  const [editing, setEditing] = useState<Task | null>(null)
  const [upcoming, setUpcoming] = useState<any[]>([])
  const [highlight, setHighlight] = useState<number | null>(null)

  const loadTasks = async () => {
    const r = await api('/api/tasks')
    setStages(r.stages)
    setSkipped(r.skipped_stages || [])
    setOpen((o) => {
      const first = r.stages.find((s: Stage) => s.total > s.done && !(r.skipped_stages || []).includes(s.key))
      return Object.keys(o).length ? o : first ? { [first.key]: true } : { [r.stages[0].key]: true }
    })
    setLoading(false)
  }
  useEffect(() => {
    loadTasks()
    api('/api/events/upcoming?limit=6').then((r) => setUpcoming(r.items)).catch(e => toast.push(e.message, 'err'))
  }, [])

  // 先展开所在阶段，等任务渲染出来再滚动。
  const locateTask = (id: number) => {
    const stage = stages.find(s => s.tasks.some(t => t.id === id))
    if (!stage) return
    if (skipped.includes(stage.key)) setShowSkipped(true)
    setOpen(o => ({ ...o, [stage.key]: true }))
    setHighlight(id)
    requestAnimationFrame(() => document.getElementById('task-' + id)?.scrollIntoView({ block: 'center', behavior: 'smooth' }))
  }
  useEffect(() => {
    if (highlight === null) return
    const timer = setTimeout(() => setHighlight(null), 2500)
    return () => clearTimeout(timer)
  }, [highlight])

  const act = (c: NextCard) => {
    const a = c.action
    if (a.type === 'open_profile') nav('/profile')
    else if (a.type === 'open_application') nav(`/applications/${a.application_id}?focus=${encodeURIComponent(a.focus_item || '')}`)
    else if (a.type === 'open_event') nav(`/schedule?event=${a.event_id}`)
    else if (a.type === 'open_change') nav(`/notices?notice=${a.notice_id}`)
    else if (a.type === 'open_notices') nav('/notices')
    else if (a.type === 'open_tasks') {
      locateTask(a.task_id)
    }
  }

  const toggleTask = async (t: Task) => {
    const next = t.status === 'done' ? 'todo' : 'done'
    setStages((ss) => ss.map((s) => (s.key === t.stage ? { ...s, tasks: s.tasks.map((x) => (x.id === t.id ? { ...x, status: next } : x)), done: s.tasks.filter((x) => (x.id === t.id ? next : x.status) === 'done').length } : s)))
    try {
      await api(`/api/tasks/${t.id}`, { method: 'PATCH', body: { status: next } })
      refreshHome()
    } catch (e: any) {
      toast.push(e.message, 'err')
      loadTasks()
    }
  }
  const addTask = async (stage: string) => {
    if (!newTitle.trim()) return
    try {
      await api('/api/tasks', { body: { stage, title: newTitle.trim() } })
      setNewTitle('')
      setAdding(null)
      loadTasks()
      refreshHome()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const saveEdit = async () => {
    if (!editing) return
    try {
      await api(`/api/tasks/${editing.id}`, { method: 'PATCH', body: { title: editing.title, description: editing.description, due_date: editing.due_date || null } })
      setEditing(null)
      refreshHome()
      loadTasks()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const removeTask = async (t: Task) => {
    try {
      await api(`/api/tasks/${t.id}`, { method: 'DELETE' })
      loadTasks()
      refreshHome()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const toggleSkip = async (stage: string) => {
    const next = skipped.includes(stage) ? skipped.filter((s) => s !== stage) : [...skipped, stage]
    setSkipped(next)
    try {
      await api('/api/tasks/skip-stage', { body: { stage, skipped: next.includes(stage) } })
      refreshHome()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  const cards = home?.cards || []
  const stats = home?.stats || {}
  const hour = new Date().getHours()
  const greet = hour < 6 ? '夜深了' : hour < 11 ? '早上好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好'
  const visibleStages = useMemo(() => stages.filter((s) => showSkipped || !skipped.includes(s.key)), [stages, skipped, showSkipped])
  const today = new Date()
  // 周一是第一列，只给本月一号指定起始列，后面的日期自动换行。
  const offset = (new Date(today.getFullYear(), today.getMonth(), 1).getDay() + 6) % 7
  const todayLabel = `${today.getMonth() + 1}月${today.getDate()}日 ${weekday(`${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`)}`

  // 日期按电脑本地时间比较，跳过的阶段不计入进度。
  const day = [today.getFullYear(), today.getMonth() + 1, today.getDate()].map(n => String(n).padStart(2, '0')).join('-')
  const tasks = stages.filter(s => !skipped.includes(s.key)).flatMap(s => s.tasks)
  const done = tasks.filter(t => t.status === 'done').length
  const due = tasks.filter(t => t.status !== 'done' && t.due_date && t.due_date <= day)
    .sort((a, b) => a.due_date!.localeCompare(b.due_date!))
  const percent = tasks.length ? Math.round(done * 100 / tasks.length) : 0

  if (loading) return <Loading large />

  return (
    <div className="main-inner dashboard">
      <div className="page-head">
        <div className="grow">
          <h1>
            {greet}{profileMap.name ? `，${profileMap.name}` : ''}
          </h1>
          <div className="page-desc">
            {todayLabel}
            {profileMap.undergrad_school ? ` · ${profileMap.undergrad_school} ${profileMap.major || ''}` : ''}
            {profileMap.rank ? ` · 排名 ${profileMap.rank}${profileMap.rank_total ? `/${profileMap.rank_total}` : ''}` : ''}
          </div>
        </div>
        <div className="page-actions">
          <AskAiButton question="请结合我的阶段任务、多校申请和近期日程，告诉我今天最该做什么，并按优先级列出行动清单。" context={{ page: 'home' }} />
          <button className="btn" onClick={() => nav('/profile')}>
            <User size={14} /> 个人档案
          </button>
          <button className="btn" onClick={() => nav('/notices')}>
            <Bell size={14} /> 浏览通知
          </button>
        </div>
      </div>

      <GrowthSummary />
      <div className="metrics">
        <button onClick={() => document.getElementById('tasks')?.scrollIntoView()}>
          <span className="completion" style={{ background: 'conic-gradient(#ffd096 ' + percent + '%, #ffffff33 0)' }} aria-hidden="true" />
          <span>任务进度<strong>{percent}%</strong></span>
        </button>
        <button onClick={() => nav('/applications')}><Layers /><span>进行中的申请<strong>{stats.active_applications ?? 0}</strong></span></button>
        <button onClick={() => nav('/materials')}><FolderOpen /><span>材料库文件<strong>{stats.materials ?? 0}</strong></span></button>
        <button onClick={() => nav('/notices?favorite=1')}><Bookmark /><span>收藏的通知<strong>{stats.favorites ?? 0}</strong></span></button>
      </div>
      <div className="desk resizable-grid from-right">
        <ResizeHandle pane="planner" />
        <div className="agenda">
          {due.length > 0 && <section className="card daily">
            <h2>今日待办 · {due.length}</h2>
            <div className="due-list">{due.map(t => (
              <button key={t.id} onClick={() => locateTask(t.id)}>
                <span className={cx('tag', t.due_date === day ? 'info' : 'err')}>{t.due_date === day ? '今天' : '逾期 ' + t.due_date}</span>
                <span className="grow">{t.title}</span><ChevronRight size={15}/>
              </button>
            ))}</div>
          </section>}

          {reminders && reminders.missed_count > 0 && (
            <div style={{ marginBottom: 14 }}>
              <Callout tone="warn" icon={<AlertTriangle size={16} />} action={<button className="btn sm" onClick={() => nav('/schedule?tab=mail')}>查看并补发</button>}>
                程序关闭期间有 <b>{reminders.missed_count}</b> 条提醒错过了发送时间。
              </Callout>
            </div>
          )}

          {cards.length > 0 && <h2>下一步</h2>}
          <div className="priorities">
            {cards.slice(0, 4).map((c, i) => (
              <div key={c.id} className={cx('next-card', i === 0 && 'primary')} onClick={() => act(c)} role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && act(c)} data-card-kind={c.kind}>
                <div className="icon">{KIND_ICON[c.kind] || <Compass size={18} />}</div>
                <div className="grow">
                  <div className="title">{c.title}</div>
                  <div className="detail">{c.detail}</div>
                </div>
                <button className={cx('btn', i === 0 ? 'primary' : '')} onClick={(e) => { e.stopPropagation(); act(c) }}>
                  {c.cta} <ArrowRight size={13} />
                </button>
              </div>
            ))}
          </div>

          <div id="tasks">
            <div className="row" style={{ marginBottom: 10 }}>
              <h2 style={{ flex: 1 }}>任务清单</h2>
              <span className="muted small">
                已完成 {done} / {tasks.length}
              </span>
              {skipped.length > 0 && (
                <button className="btn sm ghost" onClick={() => setShowSkipped((s) => !s)}>
                  {showSkipped ? '隐藏已跳过的阶段' : `显示已跳过的阶段（${skipped.length}）`}
                </button>
              )}
            </div>
            <p className="muted small" style={{ marginTop: -6, marginBottom: 12 }}>
              按阶段推进。可以跳过不需要的阶段，也可以多校并行；每条任务都可以改。
            </p>
            {visibleStages.map((s) => {
              const isOpen = !!open[s.key]
              const isSkipped = skipped.includes(s.key)
              return (
                <div className="stage" key={s.key}>
                  <div className="stage-head" onClick={() => setOpen((o) => ({ ...o, [s.key]: !o[s.key] }))}>
                    {isOpen ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                    <b style={{ flex: 1 }}>
                      {s.key}
                      {isSkipped && <span className="tag" style={{ marginLeft: 8 }}>已跳过</span>}
                    </b>
                    <div className="progress" title={`${s.done}/${s.total}`}>
                      <i style={{ width: `${s.total ? (s.done / s.total) * 100 : 0}%` }} />
                    </div>
                    <span className="small dim nowrap">
                      {s.done}/{s.total}
                    </span>
                  </div>
                  {isOpen && (
                    <div className="stage-body">
                      <div className="small muted" style={{ padding: '6px 0 8px' }}>
                        <Term>{s.key === '正式填报' ? '正式填报' : s.key === '夏令营' ? '夏令营' : s.key === '预推免' ? '预推免' : s.key === '待录取确认' ? '待录取' : s.key === '本校推免资格准备' ? '推免资格' : s.key}</Term>
                        ：{s.desc}
                        {s.official_url && (
                          <button className="btn-link" style={{ marginLeft: 6 }} onClick={() => openExternal(s.official_url!)}>
                            {s.official_label} <ExternalLink size={11} />
                          </button>
                        )}
                      </div>
                      {s.tasks.map((t) => (
                        <div className={cx('task', t.status === 'done' && 'done')} id={'task-' + t.id} key={t.id} style={highlight === t.id ? { background: 'var(--accent-soft)', borderRadius: 6 } : undefined}>
                          <input type="checkbox" checked={t.status === 'done'} onChange={() => toggleTask(t)} style={{ marginTop: 4, accentColor: 'var(--accent)' }} aria-label={t.title} />
                          <div className="title" onDoubleClick={() => setEditing({ ...t })}>
                            {t.title}
                            {t.description && <div className="desc">{t.description}</div>}
                            {t.due_date && <div className="desc">建议完成：{friendlyDay(t.due_date)}</div>}
                          </div>
                          <button className="btn icon sm ghost" title="编辑" onClick={() => setEditing({ ...t })}>
                            <span style={{ fontSize: 12 }}>改</span>
                          </button>
                          <button className="btn icon sm ghost" title="删除" onClick={() => removeTask(t)}>
                            <Trash2 size={13} />
                          </button>
                        </div>
                      ))}
                      {adding === s.key ? (
                        <div className="row" style={{ marginTop: 8 }}>
                          <input className="input sm" autoFocus value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="任务内容" onKeyDown={(e) => e.key === 'Enter' && !e.nativeEvent.isComposing && addTask(s.key)} />
                          <button className="btn sm primary" onClick={() => addTask(s.key)}>添加</button>
                          <button className="btn sm ghost" onClick={() => setAdding(null)}>取消</button>
                        </div>
                      ) : (
                        <div className="row" style={{ marginTop: 8 }}>
                          <button className="btn sm ghost" onClick={() => { setAdding(s.key); setNewTitle('') }}>
                            <Plus size={13} /> 添加任务
                          </button>
                          <span className="grow" />
                          <button className="btn sm ghost" onClick={() => toggleSkip(s.key)}>
                            {isSkipped ? '恢复此阶段' : '跳过此阶段'}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        <div className="planner">
          <button className="month-link" onClick={() => nav('/schedule')} title="打开保研日程">
            <Calendar size={17} />{today.getFullYear()} 年 {today.getMonth() + 1} 月<ArrowRight size={16} />
          </button>
          <div className="mini-month">
            {Array.from('一二三四五六日', d => <span key={d}>{d}</span>)}
            {Array.from({ length: new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate() }, (_, i) => {
              return <time key={i} style={i === 0 ? { gridColumnStart: offset + 1 } : undefined}
                aria-current={today.getDate() === i + 1 ? 'date' : undefined}>{i + 1}</time>
            })}
          </div>
          <h2>近期截止</h2>
          <div className="card" style={{ padding: '6px 16px' }}>
            {upcoming.length === 0 ? (
              <Empty title="暂无临近节点" desc="从通知创建申请后，报名起止会自动加入日程。" />
            ) : (
              upcoming.map((e) => {
                const d = parseDate(e.starts_at)
                const cd = countdown(e.starts_at)
                return (
                  <div className="deadline-row" key={e.id} onClick={() => nav(`/schedule?event=${e.id}`)} style={{ cursor: 'pointer' }}>
                    <div className="deadline-when">
                      <div className="d">{d ? d.getDate() : '—'}</div>
                      <div className="m">{d ? `${d.getMonth() + 1}月` : ''}</div>
                    </div>
                    <div className="grow">
                      <div style={{ fontWeight: 700, fontSize: 13.5 }}>{e.title}</div>
                      <div className="small muted">
                        {e.kind} · {e.is_official ? '院方截止' : '个人计划'} · {fmtDate(e.starts_at)}
                      </div>
                    </div>
                    <span className={cx('tag', cd.tone === 'dim' ? '' : cd.tone)} style={{ alignSelf: 'center' }}>{cd.text}</span>
                  </div>
                )
              })
            )}
          </div>
          <div className="small dim" style={{ marginTop: 10 }}>
            提醒服务：{reminders?.state === 'running' ? '运行中' : '已暂停'} · 上次检查 {fmtAgo(reminders?.last_check_at)}
          </div>
        </div>
      </div>

      <Modal
        open={!!editing}
        title="编辑任务"
        onClose={() => setEditing(null)}
        footer={
          <>
            <button className="btn" onClick={() => setEditing(null)}>取消</button>
            <button className="btn primary" onClick={saveEdit}>保存</button>
          </>
        }
      >
        {editing && (
          <div className="stack">
            <div className="field">
              <label>任务内容</label>
              <input className="input" value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} />
            </div>
            <div className="field">
              <label>说明</label>
              <textarea className="textarea" value={editing.description || ''} onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
            </div>
            <div className="field">
              <label>建议完成日期（可选）</label>
              <input className="input" type="date" value={editing.due_date || ''} onChange={(e) => setEditing({ ...editing, due_date: e.target.value })} />
            </div>
          </div>
        )}
      </Modal>
      <button style={{ display: 'none' }} onClick={() => { refreshAll(); }} aria-hidden>
        <X size={1} />
      </button>
    </div>
  )
}

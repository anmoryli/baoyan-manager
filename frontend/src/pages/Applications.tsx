import { ResizeHandle } from '../components/ResizeHandle'
import { NoticeReader } from '../components/NoticeReader'
import { usePages } from '../components/Paging'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Archive, ArrowUpRight, Calendar, Check, ChevronDown, ChevronRight, Download, Eye, FilePlus2, FileText, GripVertical, Image as ImageIcon, Layers, Lock, Plus, RefreshCw, Save, Settings2, Trash2, Upload, X } from 'lucide-react'
import { api, fileUrl, upload } from '../lib/api'
import { useApp } from '../state'
import { PdfViewer, usePanel } from '../components/PdfViewer'
import { chooseImage, convertDocx, hasShell, openExternal, saveFile } from '../lib/bridge'
import type { AppField, AppItem, Application, Issue, Layout, PreviewInfo } from '../lib/types'
import { countdown, cx, fmtDateTime, fmtSize, toLocalInput } from '../lib/format'
import { Callout, Confirm, Empty, Field, Loading, Modal, Segmented, Switch, Tabs, Tag, useToast } from '../components/ui'
import { AskAiButton } from '../components/AskAiButton'

const BATCHES = ['夏令营', '预推免', '正式填报', '复试', '其他']
const STATUSES = ['准备中', '已提交', '已入营', '未入营', '复试中', '待录取', '已确认', '已放弃']
const CATEGORIES = ['成绩单', '排名证明', '个人陈述', '推荐信', '英语成绩', '获奖证书', '科研证明', '身份证明', '申请表', '简历', '其他']
const COVER_FIELDS: [string, string][] = [['name', '姓名'], ['undergrad_school', '本科院校'], ['target_school', '目标学校'], ['college', '学院'], ['program', '方向'], ['advisor', '导师'], ['date', '日期']]
type TabKey = 'overview' | 'fields' | 'items' | 'preview' | 'export' | 'timeline'

function useDragList<T extends { id: number }>(items: T[], onReorder: (ids: number[]) => void) {
  const [dragId, setDragId] = useState<number | null>(null)
  const [overId, setOverId] = useState<number | null>(null)
  const handleProps = (id: number) => ({
    draggable: true,
    onDragStart: (e: React.DragEvent) => {
      setDragId(id)
      e.dataTransfer.effectAllowed = 'move'
    },
    onDragEnd: () => {
      setDragId(null)
      setOverId(null)
    },
  })
  const rowProps = (id: number) => ({
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault()
      setOverId(id)
    },
    onDragLeave: () => setOverId((o) => (o === id ? null : o)),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault()
      if (dragId === null || dragId === id) return
      const ids = items.map((x) => x.id)
      const from = ids.indexOf(dragId)
      const to = ids.indexOf(id)
      ids.splice(from, 1)
      ids.splice(to, 0, dragId)
      setDragId(null)
      setOverId(null)
      onReorder(ids)
    },
  })
  return { dragId, overId, handleProps, rowProps }
}

export default function Applications() {
  const { id } = useParams()
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const toast = useToast()
  const { refreshHome } = useApp()
  const { open } = usePanel()
  const [tree, setTree] = useState<any[]>([])
  const [board, setBoard] = useState(false)
  const [query, setQuery] = useState('')
  const [flat, setFlat] = useState<any[]>([])
  const [app, setApp] = useState<Application | null>(null)
  const [loading, setLoading] = useState(true)
  const [tab, setTab] = useState<TabKey>('overview')
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  const [newAppOpen, setNewAppOpen] = useState(false)
  const [nodeModal, setNodeModal] = useState<{ kind: 'school' | 'college' | 'program'; parentId?: number; parentName?: string } | null>(null)
  const [nodeName, setNodeName] = useState('')
  const [nodeExtra, setNodeExtra] = useState('')
  const [delNode, setDelNode] = useState<{ kind: string; id: number; name: string } | null>(null)
  const [delApp, setDelApp] = useState<Application | null>(null)

  const loadTree = useCallback(async () => {
    const [t, a] = await Promise.all([api('/api/hierarchy/tree'), api('/api/applications')])
    setTree(t.schools)
    setFlat(a.items)
  }, [])
  const loadApp = useCallback(async (aid: number) => {
    const r = await api(`/api/applications/${aid}`)
    setApp(r.application)
    return r.application as Application
  }, [])

  useEffect(() => {
    ;(async () => {
      setLoading(true)
      await loadTree()
      if (id) await loadApp(Number(id)).catch(() => setApp(null))
      else setApp(null)
      setLoading(false)
    })()
  }, [id, loadTree, loadApp])

  useEffect(() => {
    const focus = sp.get('focus')
    if (focus && app) setTab('items')
  }, [sp, app])

  // 按实际状态分栏，列表和看板共用搜索结果。
  const matches = flat.filter(a => [a.school_name, a.college_name, a.program_name, a.batch, a.status]
    .join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const paged = usePages(matches, query)
  const statuses = Array.from(new Set(paged.rows.map(a => a.status)))

  const select = (aid: number) => {
    setSp({})
    nav(`/applications/${aid}`)
  }
  const refresh = async () => {
    await loadTree()
    if (app) await loadApp(app.id)
    refreshHome()
  }

  const createNode = async () => {
    if (!nodeModal || !nodeName.trim()) return
    try {
      if (nodeModal.kind === 'school') await api('/api/schools', { body: { name: nodeName.trim(), region: nodeExtra } })
      else if (nodeModal.kind === 'college') await api('/api/colleges', { body: { school_id: nodeModal.parentId, name: nodeName.trim() } })
      else await api('/api/programs', { body: { college_id: nodeModal.parentId, name: nodeName.trim(), discipline: nodeExtra } })
      setNodeModal(null)
      setNodeName('')
      setNodeExtra('')
      loadTree()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const removeNode = async () => {
    if (!delNode) return
    try {
      await api(`/api/${delNode.kind}s/${delNode.id}`, { method: 'DELETE' })
      setDelNode(null)
      loadTree()
    } catch (e: any) {
      toast.push(e.message, 'err')
      setDelNode(null)
    }
  }
  const removeApp = async () => {
    if (!delApp) return
    try {
      await api(`/api/applications/${delApp.id}`, { method: 'DELETE' })
      setDelApp(null)
      toast.push('申请已删除')
      nav('/applications')
      loadTree()
      refreshHome()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  const showNotice = async (noticeId: number) => {
    try {
      const r = await api(`/api/notices/${noticeId}`)
      const n = r.notice
      open(
        n.title,
        <NoticeReader key={noticeId} notice={n}>
          <div className="stack">
            <dl className="kv">
              <dt>学校</dt><dd>{n.school || '未注明'}</dd>
              <dt>学院</dt><dd>{n.college || '未注明'}</dd>
              <dt>申请年度</dt><dd>{n.year || '未注明'}</dd>
              <dt>报名起止</dt><dd>{n.apply_start || '未注明'} ~ {n.apply_end || '未注明'}{n.deadline_time_note ? `（${n.deadline_time_note}）` : ''}</dd>
              <dt>原文</dt><dd><button className="btn-link" onClick={() => openExternal(n.url)}>打开原文 <ArrowUpRight size={11} /></button></dd>
            </dl>
            <div>
              <div className="section-title" style={{ marginTop: 4 }}>申请条件（官网明文）</div>
              {n.conditions.length ? n.conditions.map((c: string, i: number) => <div key={i} className="small" style={{ padding: '3px 0' }}>• {c}</div>) : <div className="small dim">正文中未提取到明确条件</div>}
            </div>
            <div>
              <div className="section-title">材料清单</div>
              {n.materials.length ? n.materials.map((c: string, i: number) => <div key={i} className="small" style={{ padding: '3px 0' }}>• {c}</div>) : <div className="small dim">正文中未提取到材料清单</div>}
            </div>
            <div className="small dim">抓取时间：{fmtDateTime(n.fetched_at)}</div>
          </div>
        </NoticeReader>,
        `notice-${noticeId}`,
      )
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  const toggle = (key: string) => setCollapsed((c) => ({ ...c, [key]: !c[key] }))

  return (
    <div className="main-inner wide">
      <div className="page-head">
        <div className="grow">
          <h1>多校申请</h1>
          <div className="page-desc">学校 → 学院 → 方向或项目 → 本次申请。同一方向可以分别建立夏令营和预推免申请；每份申请的字段顺序、材料清单、文件版本和排版各自独立。</div>
        </div>
        <div className="page-actions">
          <AskAiButton
            question={app ? `请分析当前申请「${app.school_name} ${app.college_name} ${app.program_name}」的进度、缺失材料、关联日程和下一步。` : '请汇总我的多校申请进度、必交材料缺口和最近截止事项，给出下一步行动清单。'}
            context={{ page: 'applications', ...(app ? { application_id: app.id } : {}) }}
            label={app ? '分析当前申请' : '问 AI'}
          />
          <button className="btn" onClick={() => setNodeModal({ kind: 'school' })}>
            <Plus size={14} /> 新建学校
          </button>
          <button className="btn primary" onClick={() => setNewAppOpen(true)}>
            <Plus size={14} /> 新建申请
          </button>
        </div>
      </div>

      <div className="split resizable-grid">
        <ResizeHandle pane="schools" />
        <div className="card" style={{ padding: '12px 10px' }}>
          <div className="tree">
            {tree.length === 0 ? (
              <Empty title="还没有学校" desc="点“新建学校”开始，或从保研通知一键创建申请。" />
            ) : (
              tree.map((s) => (
                <div key={s.id}>
                  <div className="tree-node" onClick={() => toggle(`s${s.id}`)}>
                    {collapsed[`s${s.id}`] ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                    <span className="tree-label" title={s.name}><b>{s.name}</b></span>
                    <span className="tree-actions" onClick={(e) => e.stopPropagation()}>
                      <button className="btn icon sm ghost" title="添加学院" onClick={() => setNodeModal({ kind: 'college', parentId: s.id, parentName: s.name })}><Plus size={13} /></button>
                      <button className="btn icon sm ghost" title="删除学校" onClick={() => setDelNode({ kind: 'school', id: s.id, name: s.name })}><Trash2 size={12} /></button>
                    </span>
                  </div>
                  {!collapsed[`s${s.id}`] && (
                    <div className="tree-children">
                      {s.colleges.length === 0 && <div className="small dim" style={{ padding: '3px 8px' }}>暂无学院</div>}
                      {s.colleges.map((c: any) => (
                        <div key={c.id}>
                          <div className="tree-node" onClick={() => toggle(`c${c.id}`)}>
                            {collapsed[`c${c.id}`] ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                            <span className="tree-label" title={c.name}>{c.name}</span>
                            <span className="tree-actions" onClick={(e) => e.stopPropagation()}>
                              <button className="btn icon sm ghost" title="添加方向" onClick={() => setNodeModal({ kind: 'program', parentId: c.id, parentName: c.name })}><Plus size={13} /></button>
                              <button className="btn icon sm ghost" title="删除学院" onClick={() => setDelNode({ kind: 'college', id: c.id, name: c.name })}><Trash2 size={12} /></button>
                            </span>
                          </div>
                          {!collapsed[`c${c.id}`] && (
                            <div className="tree-children">
                              {c.programs.length === 0 && <div className="small dim" style={{ padding: '3px 8px' }}>暂无方向</div>}
                              {c.programs.map((p: any) => (
                                <div key={p.id}>
                                  <div className="tree-node" onClick={() => toggle(`p${p.id}`)}>
                                    {collapsed[`p${p.id}`] ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                                    <span className="tree-label" title={p.name}>{p.name}</span>
                                    <span className="tree-actions" onClick={(e) => e.stopPropagation()}>
                                      <button className="btn icon sm ghost" title="在这个方向下新建申请" onClick={() => setNewAppOpen(true)}><Layers size={12} /></button>
                                      <button className="btn icon sm ghost" title="删除方向" onClick={() => setDelNode({ kind: 'program', id: p.id, name: p.name })}><Trash2 size={12} /></button>
                                    </span>
                                  </div>
                                  {!collapsed[`p${p.id}`] && (
                                    <div className="tree-children">
                                      {p.applications.length === 0 && <div className="small dim" style={{ padding: '3px 8px' }}>暂无申请</div>}
                                      {p.applications.map((a: any) => (
                                        <div key={a.id} className={cx('tree-node', app?.id === a.id && 'active')} onClick={() => select(a.id)}>
                                          <span className="tree-label" title={`${a.batch} · ${a.status}`}>
                                            {a.batch} <span className="dim">· {a.status}</span>
                                          </span>
                                          {a.missing > 0 && <span className="tag err" title="缺少必交材料">缺 {a.missing}</span>}
                                          {a.archived ? <span className="tag">已归档</span> : null}
                                        </div>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>

        <div>
          {loading ? (
            <Loading />
          ) : app ? (
            <AppDetail key={app.id} app={app} tab={tab} setTab={setTab} reload={loadApp} refresh={refresh} onDelete={() => setDelApp(app)} showNotice={showNotice} focusLabel={sp.get('focus')} />
          ) : (
            <div>
              <div className="card">
                <div className="card-title">
                  <span className="grow">全部申请</span>
                  <span className="small dim">{matches.length} 份</span>
                </div>
                {flat.length > 0 && <div className="row" style={{marginBottom:14}}>
                  <input type="search" className="input grow" aria-label="搜索申请" placeholder="搜索院校、方向、批次或状态" value={query} onChange={e => setQuery(e.target.value)} />
                  <button className="btn" onClick={() => setBoard(!board)}>{board ? '切换列表' : '切换看板'}</button>
                </div>}
                {paged.controls}
                {flat.length === 0 ? (
                  <Empty title="还没有申请" desc="可以从“保研通知”里一键创建，或点右上角“新建申请”。" />
                ) : !matches.length ? <Empty title="没有匹配的申请" desc="试试学校简称以外的关键词，或清空搜索框。" /> : board ? (
                  <div className="board">
                    {statuses.map(status => <section key={status}>
                      <h3>{status}</h3>
                      {paged.rows.filter(a => a.status === status).map(a => (
                        <button key={a.id} onClick={() => select(a.id)}>
                          <b>{a.school_name} · {a.college_name}</b>
                          <span className="muted small">{a.program_name} · {a.batch}</span>
                          {a.deadline && <span className="small">截止 {a.deadline} · {countdown(a.deadline).text}</span>}
                          {a.missing > 0 && <span className="tag err">缺 {a.missing} 项材料</span>}
                        </button>
                      ))}
                    </section>)}
                  </div>
                ) : (
                  <div className="stack">
                    {paged.rows.map((a) => {
                      const cd = countdown(a.deadline)
                      return (
                        <div key={a.id} className="list-item" onClick={() => select(a.id)}>
                          <div className="grow">
                            <div className="list-title">{a.school_name} · {a.college_name} · {a.program_name}</div>
                            <div className="list-meta">
                              <Tag>{a.batch}</Tag>
                              <Tag tone={a.status === '已确认' ? 'ok' : a.status === '已放弃' ? '' : 'info'}>{a.status}</Tag>
                              {a.deadline && <span>截止 {a.deadline}</span>}
                              {a.deadline && <Tag tone={cd.tone === 'dim' ? '' : cd.tone}>{cd.text}</Tag>}
                              <span>{a.item_count} 项材料</span>
                              {a.missing_required?.length > 0 && <Tag tone="err">缺 {a.missing_required.length} 项必交</Tag>}
                              {a.archived ? <Tag>已归档</Tag> : null}
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <Modal
        open={!!nodeModal}
        title={nodeModal?.kind === 'school' ? '新建学校' : nodeModal?.kind === 'college' ? `在「${nodeModal.parentName}」下添加学院` : `在「${nodeModal?.parentName}」下添加方向或项目`}
        onClose={() => setNodeModal(null)}
        footer={<><button className="btn" onClick={() => setNodeModal(null)}>取消</button><button className="btn primary" onClick={createNode}>创建</button></>}
      >
        <div className="stack">
          <Field label="名称">
            <input className="input" autoFocus value={nodeName} onChange={(e) => setNodeName(e.target.value)} placeholder={nodeModal?.kind === 'school' ? '如：浙江大学' : nodeModal?.kind === 'college' ? '如：计算机科学与技术学院' : '如：计算机科学与技术'} onKeyDown={(e) => e.key === 'Enter' && !e.nativeEvent.isComposing && createNode()} />
          </Field>
          {nodeModal?.kind === 'school' && (
            <Field label="地区（可选）">
              <input className="input" value={nodeExtra} onChange={(e) => setNodeExtra(e.target.value)} placeholder="如：浙江" />
            </Field>
          )}
          {nodeModal?.kind === 'program' && (
            <Field label="所属学科（可选）">
              <input className="input" value={nodeExtra} onChange={(e) => setNodeExtra(e.target.value)} placeholder="如：计算机科学与技术" />
            </Field>
          )}
        </div>
      </Modal>

      <NewApplicationModal open={newAppOpen} tree={tree} onClose={() => setNewAppOpen(false)} onCreated={async (aid) => { setNewAppOpen(false); await loadTree(); nav(`/applications/${aid}`); refreshHome() }} />

      <Confirm open={!!delNode} title={`删除${delNode?.kind === 'school' ? '学校' : delNode?.kind === 'college' ? '学院' : '方向'}`} message={`确定删除「${delNode?.name}」吗？只有下面没有申请时才能删除。`} confirmText="删除" danger onConfirm={removeNode} onCancel={() => setDelNode(null)} />
      <Confirm open={!!delApp} title="删除申请" message={`确定删除「${delApp?.school_name} ${delApp?.college_name} ${delApp?.program_name} ${delApp?.batch}」吗？材料库里的文件不会受影响。`} confirmText="删除" danger onConfirm={removeApp} onCancel={() => setDelApp(null)} />
    </div>
  )
}

// ---------------------------------------------------------------- 新建申请

function NewApplicationModal({ open, tree, onClose, onCreated }: { open: boolean; tree: any[]; onClose: () => void; onCreated: (id: number) => void }) {
  const toast = useToast()
  const [schoolId, setSchoolId] = useState('')
  const [collegeId, setCollegeId] = useState('')
  const [programId, setProgramId] = useState('')
  const [newSchool, setNewSchool] = useState('')
  const [newCollege, setNewCollege] = useState('')
  const [newProgram, setNewProgram] = useState('')
  const [batch, setBatch] = useState('夏令营')
  const [year, setYear] = useState(String(new Date().getFullYear() + 1))
  const [busy, setBusy] = useState(false)
  const school = tree.find((s) => String(s.id) === schoolId)
  const college = school?.colleges.find((c: any) => String(c.id) === collegeId)
  const create = async () => {
    setBusy(true)
    try {
      const body: any = { batch, year: Number(year) || null }
      if (schoolId) body.school_id = Number(schoolId)
      else if (newSchool.trim()) body.school_name = newSchool.trim()
      else throw new Error('请选择或填写学校')
      if (collegeId) body.college_id = Number(collegeId)
      else if (newCollege.trim()) body.college_name = newCollege.trim()
      if (programId) body.program_id = Number(programId)
      else if (newProgram.trim()) body.program_name = newProgram.trim()
      const r = await api('/api/applications', { body })
      toast.push('申请已创建，填报字段已按档案预填', 'ok')
      onCreated(r.application.id)
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal open={open} title="新建申请" onClose={onClose} footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn primary" onClick={create} disabled={busy}>{busy ? '创建中…' : '创建'}</button></>}>
      <div className="stack">
        <Field label="学校">
          <select className="select" value={schoolId} onChange={(e) => { setSchoolId(e.target.value); setCollegeId(''); setProgramId('') }}>
            <option value="">＋ 新学校</option>
            {tree.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          {!schoolId && <input className="input" value={newSchool} onChange={(e) => setNewSchool(e.target.value)} placeholder="输入学校名称" />}
        </Field>
        <Field label="学院">
          <select className="select" value={collegeId} onChange={(e) => { setCollegeId(e.target.value); setProgramId('') }} disabled={!schoolId}>
            <option value="">＋ 新学院</option>
            {(school?.colleges || []).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          {(!collegeId || !schoolId) && <input className="input" value={newCollege} onChange={(e) => setNewCollege(e.target.value)} placeholder="输入学院名称（留空则记为“待确认学院”）" />}
        </Field>
        <Field label="方向或项目">
          <select className="select" value={programId} onChange={(e) => setProgramId(e.target.value)} disabled={!collegeId}>
            <option value="">＋ 新方向</option>
            {(college?.programs || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {(!programId || !collegeId) && <input className="input" value={newProgram} onChange={(e) => setNewProgram(e.target.value)} placeholder="输入方向名称（留空则记为“待确认方向”）" />}
        </Field>
        <div className="grid-2">
          <Field label="批次">
            <select className="select" value={batch} onChange={(e) => setBatch(e.target.value)}>{BATCHES.map((b) => <option key={b}>{b}</option>)}</select>
          </Field>
          <Field label="申请年度">
            <input className="input" value={year} onChange={(e) => setYear(e.target.value)} inputMode="numeric" />
          </Field>
        </div>
        <Callout tone="plain">同一方向可以分别建立夏令营和预推免申请，它们互不影响。</Callout>
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 申请详情

function AppDetail({ app, tab, setTab, reload, refresh, onDelete, showNotice, focusLabel }: { app: Application; tab: TabKey; setTab: (t: TabKey) => void; reload: (id: number) => Promise<Application>; refresh: () => Promise<void>; onDelete: () => void; showNotice: (id: number) => void; focusLabel: string | null }) {
  const toast = useToast()
  const [editingInfo, setEditingInfo] = useState(false)
  const [patching, setPatching] = useState(false)
  const patch = async (body: any, silent = false) => {
    setPatching(true)
    try {
      const r = await api(`/api/applications/${app.id}`, { method: 'PATCH', body })
      await reload(app.id)
      if (!silent) toast.push('已保存', 'ok')
      return r.application as Application
    } catch (e: any) {
      toast.push(e.message, 'err')
      return null
    } finally {
      setPatching(false)
    }
  }
  const [notes, setNotes] = useState(app.notes || '')
  const [deadline, setDeadline] = useState(app.deadline || '')
  const [maxPages, setMaxPages] = useState(app.max_total_pages ? String(app.max_total_pages) : '')
  useEffect(() => {
    setNotes(app.notes || '')
    setDeadline(app.deadline || '')
    setMaxPages(app.max_total_pages ? String(app.max_total_pages) : '')
  }, [app.id, app.notes, app.deadline, app.max_total_pages])

  const missing = app.missing_required || []
  const cd = countdown(app.deadline)

  return (
    <div>
      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          <div className="grow">
            <div className="row wrap" style={{ gap: 8 }}>
              <h2>{app.school_name} · {app.college_name} · {app.program_name}</h2>
              <Tag tone="accent">{app.batch}</Tag>
              {app.year && <Tag outline>{app.year} 年</Tag>}
              {app.archived ? <Tag>已归档</Tag> : null}
            </div>
            <div className="list-meta">
              <span>状态</span>
              <select className="select sm" style={{ width: 'auto' }} value={app.status} onChange={(e) => patch({ status: e.target.value })}>
                {STATUSES.map((s) => <option key={s}>{s}</option>)}
              </select>
              {app.deadline && <span>报名截止 {app.deadline}</span>}
              {app.deadline && <Tag tone={cd.tone === 'dim' ? '' : cd.tone}>{cd.text}</Tag>}
              {app.entry_url && <button className="btn-link" onClick={() => openExternal(app.entry_url)}>报名入口 <ArrowUpRight size={11} /></button>}
              {app.notice_id && <button className="btn-link" onClick={() => showNotice(app.notice_id!)}>查看通知原文</button>}
            </div>
          </div>
          <button className="btn sm" onClick={() => patch({ archived: app.archived ? 0 : 1 })} title="归档后不再出现在首页的进行中列表">
            <Archive size={13} /> {app.archived ? '取消归档' : '归档'}
          </button>
          <button className="btn sm danger" onClick={onDelete}><Trash2 size={13} /></button>
        </div>
        {missing.length > 0 && tab !== 'items' && (
          <div style={{ marginTop: 12 }}>
            <Callout tone="err" action={<button className="btn sm" onClick={() => setTab('items')}>去补齐</button>}>
              还缺必交材料：{missing.join('、')}
            </Callout>
          </div>
        )}
      </div>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { key: 'overview', label: '概览' },
          { key: 'fields', label: '填报字段', count: app.fields.length },
          { key: 'items', label: '材料清单', count: app.items.length },
          { key: 'preview', label: '排版预览' },
          { key: 'export', label: '导出' },
          { key: 'timeline', label: '时间线', count: app.events.length },
        ]}
      />
      {tab === 'overview' && (
        <div className="card">
          <div className="card-title">
            <span className="grow">报名信息</span>
            <button className="btn sm" aria-expanded={editingInfo} onClick={() => setEditingInfo(!editingInfo)}>
              {editingInfo ? '返回概览' : '编辑信息'}
            </button>
          </div>
          {editingInfo ? (
            <div className="form-grid">
              <Field label="报名开始">
                <input className="input" type="date" value={app.apply_start || ''} onChange={(e) => patch({ apply_start: e.target.value || null }, true)} />
              </Field>
              <Field label="报名截止" hint="用于首页提醒与导出文件命名。">
                <input className="input" type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} onBlur={() => deadline !== (app.deadline || '') && patch({ deadline: deadline || null })} />
              </Field>
              <Field label="总页数上限（院方要求）" hint="留空表示不限制。超出时预览会提示具体页数。">
                <input className="input" value={maxPages} onChange={(e) => setMaxPages(e.target.value)} inputMode="numeric" placeholder="如 20" onBlur={() => { const v = maxPages.trim() === '' ? null : Number(maxPages); if (v !== app.max_total_pages) patch({ max_total_pages: v }) }} />
              </Field>
              <Field label="报名入口">
                <input className="input" value={app.entry_url || ''} onChange={(e) => patch({ entry_url: e.target.value }, true)} onBlur={() => undefined} placeholder="https://" />
              </Field>
              <Field label="备注" full>
                <textarea className="textarea" value={notes} onChange={(e) => setNotes(e.target.value)} onBlur={() => notes !== (app.notes || '') && patch({ notes })} placeholder="记录考核形式、联系导师、特殊要求等" />
              </Field>
              <Field label="结果" full>
                <div className="row wrap">
                  {['', '已录取', '未录取', '已放弃', '候补'].map((o) => (
                    <button key={o || 'none'} className={cx('btn sm', (app.outcome || '') === o && 'soft')} onClick={() => patch({ outcome: o })}>{o || '未填写'}</button>
                  ))}
                </div>
              </Field>
            </div>
          ) : (
            <dl className="record-values">
              <dt>报名时间</dt><dd>{app.apply_start || '待定'} 至 {app.deadline || '待定'}</dd>
              <dt>页数上限</dt><dd>{app.max_total_pages ? app.max_total_pages + ' 页' : '不限'}</dd>
              <dt>报名入口</dt><dd>{app.entry_url ?
                <button className="btn-link" onClick={() => openExternal(app.entry_url)}>{app.entry_url} <ArrowUpRight size={12} /></button> : '—'}</dd>
              <dt>备注</dt><dd>{app.notes || '—'}</dd>
              <dt>结果</dt><dd>{app.outcome || '—'}</dd>
            </dl>
          )}
          <div className="divider" />
          <div className="row wrap" style={{ gap: 8 }}>
            <span className="small muted">清单概览：</span>
            {app.items.length === 0 ? <span className="small dim">还没有材料项</span> : app.items.map((i) => (
              <Tag key={i.id} tone={i.version_id ? '' : i.required ? 'err' : 'warn'}>{i.label}{i.version_id ? '' : '（缺）'}</Tag>
            ))}
            <span className="grow" />
            <button className="btn sm" onClick={() => setTab('items')}>管理清单</button>
          </div>
          {patching && <div className="small dim" style={{ marginTop: 8 }}>保存中…</div>}
        </div>
      )}
      {tab === 'fields' && <FieldsTab app={app} reload={() => reload(app.id)} />}
      {tab === 'items' && <ItemsTab app={app} reload={() => reload(app.id)} refresh={refresh} setTab={setTab} focusLabel={focusLabel} />}
      {tab === 'preview' && <PreviewTab app={app} reload={() => reload(app.id)} setTab={setTab} />}
      {tab === 'export' && <ExportTab app={app} reload={() => reload(app.id)} setTab={setTab} />}
      {tab === 'timeline' && <TimelineTab app={app} reload={() => reload(app.id)} />}
    </div>
  )
}

// ---------------------------------------------------------------- 填报字段

function FieldsTab({ app, reload }: { app: Application; reload: () => Promise<any> }) {
  const toast = useToast()
  const [editingFields, setEditingFields] = useState(false)
  const [fields, setFields] = useState<AppField[]>(app.fields)
  useEffect(() => setFields(app.fields), [app.fields])
  const dnd = useDragList(fields, async (ids) => {
    const prev = fields
    setFields(ids.map((id) => fields.find((f) => f.id === id)!))
    try {
      await api(`/api/applications/${app.id}/fields/order`, { method: 'PUT', body: { ids } })
      await reload()
    } catch (e: any) {
      toast.push(e.message, 'err')
      setFields(prev)
    }
  })
  const saveField = async (f: AppField, body: Partial<AppField>) => {
    setFields((fs) => fs.map((x) => (x.id === f.id ? { ...x, ...body } : x)))
    try {
      await api(`/api/applications/${app.id}/fields/${f.id}`, { method: 'PATCH', body })
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const add = async () => {
    try {
      await api(`/api/applications/${app.id}/fields`, { body: { label: '新字段', value: '' } })
      await reload()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const remove = async (f: AppField) => {
    try {
      await api(`/api/applications/${app.id}/fields/${f.id}`, { method: 'DELETE' })
      await reload()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  return (
    <div className="card">
      <div className="card-title">
        <span className="grow">填报字段</span>
        <button className="btn sm" aria-expanded={editingFields} onClick={() => setEditingFields(!editingFields)}>
          {editingFields ? '返回对照表' : '编辑字段'}
        </button>
        <button className="btn sm" onClick={() => { setEditingFields(true); void add() }}><Plus size={13} /> 添加字段</button>
      </div>
      {editingFields && <p className="small muted">修改会自动保存，拖动左侧手柄可调整顺序。</p>}
      {fields.length === 0 ? (
        <Empty title="没有填报字段" desc="添加你在这所学校需要填写的项目。" />
      ) : !editingFields ? (
        <dl className="record-values">
          {fields.map(f => (
            <React.Fragment key={f.id}>
              <dt>{f.label}{f.required && <span className="required-mark" aria-label="必填"> *</span>}</dt>
              <dd>{f.value || '—'}</dd>
            </React.Fragment>
          ))}
        </dl>
      ) : (
        <div>
          {fields.map((f, i) => (
            <div key={f.id} className={cx('item-row', dnd.dragId === f.id && 'dragging', dnd.overId === f.id && 'drag-over')} {...dnd.rowProps(f.id)}>
              <span className="drag-handle" title="拖动排序" {...dnd.handleProps(f.id)}><GripVertical size={15} /></span>
              <span className="dim small" style={{ width: 20 }}>{i + 1}</span>
              <input className="input sm" style={{ width: 130, flex: '0 0 auto' }} value={f.label} onChange={(e) => saveField(f, { label: e.target.value })} aria-label="字段名称" />
              <input className="input sm grow" value={f.value} placeholder={f.hint || '填写内容'} onChange={(e) => saveField(f, { value: e.target.value })} aria-label={f.label} />
              <label className="checkbox small nowrap"><input type="checkbox" checked={f.required} onChange={(e) => saveField(f, { required: e.target.checked })} />必填</label>
              <button className="btn icon sm ghost" onClick={() => remove(f)} title="删除"><Trash2 size={13} /></button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- 材料清单

function ItemsTab({ app, reload, refresh, setTab, focusLabel }: { app: Application; reload: () => Promise<any>; refresh: () => Promise<void>; setTab: (t: TabKey) => void; focusLabel: string | null }) {
  const toast = useToast()
  const [items, setItems] = useState<AppItem[]>(app.items)
  const [pickerFor, setPickerFor] = useState<{ itemId?: number } | null>(null)
  const [editing, setEditing] = useState<AppItem | null>(null)
  const [uploadFor, setUploadFor] = useState<{ item: AppItem; mode: 'new' | 'version' } | null>(null)
  const [preview, setPreview] = useState<PreviewInfo | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => setItems(app.items), [app.items])
  useEffect(() => {
    api(`/api/applications/${app.id}/preview`, { method: 'POST' }).then(setPreview).catch(() => {})
  }, [app.id])
  useEffect(() => {
    if (!focusLabel) return
    const el = document.querySelector(`[data-item-label="${CSS.escape(focusLabel)}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [focusLabel, items.length])

  const pageOf = (id: number) => preview?.items.find((i) => i.item_id === id)?.start_page ?? null

  const reorder = async (ids: number[]) => {
    const prev = items
    setItems(ids.map((id) => items.find((i) => i.id === id)!))
    try {
      const r = await api(`/api/applications/${app.id}/items/order`, { method: 'PUT', body: { ids } })
      setItems(r.application.items)
      setPreview(await api(`/api/applications/${app.id}/preview`, { method: 'POST' }))
      toast.push('顺序已保存，目录和页码已同步更新', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
      setItems(prev)
    }
  }
  const dnd = useDragList(items, reorder)

  const addEmpty = async () => {
    try {
      await api(`/api/applications/${app.id}/items`, { body: { label: '新材料', required: true } })
      await reload()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const removeItem = async (it: AppItem) => {
    try {
      await api(`/api/applications/${app.id}/items/${it.id}`, { method: 'DELETE' })
      await reload()
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const saveItem = async (it: AppItem, body: any) => {
    setBusy(true)
    try {
      const r = await api(`/api/applications/${app.id}/items/${it.id}`, { method: 'PATCH', body })
      setItems((xs) => xs.map((x) => (x.id === it.id ? r.item : x)))
      await reload()
      setPreview(await api(`/api/applications/${app.id}/preview`, { method: 'POST' }))
      setEditing(null)
      toast.push('已保存', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setBusy(false)
    }
  }
  const fix = (iss: Issue) => {
    const it = items.find((i) => iss.item_id !== null && i.id === iss.item_id)
    if (iss.fix.type === 'picker') setPickerFor({ itemId: iss.item_id ?? undefined })
    else if (iss.fix.type === 'item' && it) setEditing(it)
    else if (iss.fix.type === 'convert' && it) convertItem(it)
    else if (iss.fix.type === 'layout') setTab('preview')
    else if (iss.fix.type === 'order') reorder(items.map((i) => i.id))
  }
  const convertItem = async (it: AppItem) => {
    if (!it.file_path) return
    const dst = it.file_path.replace(/[^/\\]+$/, 'converted.pdf')
    try {
      const res = await convertDocx(it.file_path, dst)
      const body = res.ok ? { pdf_path: dst } : { method: 'simple' }
      await api(`/api/materials/${it.material_id}/versions/${it.version_id}/convert`, { body })
      await reload()
      setPreview(await api(`/api/applications/${app.id}/preview`, { method: 'POST' }))
      toast.push(res.ok ? '已用桌面排版引擎转换' : '桌面排版引擎不可用，已使用简化转换（仅保留文字）', res.ok ? 'ok' : undefined)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const issues = preview?.validation || []

  return (
    <div>
      <div className="card">
        <div className="card-title">
          <span className="grow">材料清单</span>
          <button className="btn sm" onClick={addEmpty}><Plus size={13} /> 添加空项</button>
          <button className="btn sm primary" onClick={() => setPickerFor({})}><FilePlus2 size={13} /> 从材料库选择</button>
        </div>
        <p className="small muted" style={{ marginTop: -4 }}>
          拖动调整顺序，只影响本申请。通用材料可以用于任何申请；专用材料只在本申请有权使用时出现。
        </p>
        {issues.length > 0 && (
          <div style={{ marginBottom: 12 }}>
            {issues.map((iss, i) => (
              <div key={i} className={cx('issue', iss.level)}>
                <span className="grow">{iss.message}</span>
                {iss.fix?.label && <button className="btn sm" onClick={() => fix(iss)}>{iss.fix.label}</button>}
              </div>
            ))}
          </div>
        )}
        {items.length === 0 ? (
          <Empty title="清单是空的" desc="从材料库选择文件，或添加空项后再补传。" action={<button className="btn primary" onClick={() => setPickerFor({})}>从材料库选择</button>} />
        ) : (
          items.map((it, i) => {
            const pg = pageOf(it.id)
            return (
              <div
                key={it.id}
                data-item-label={it.label}
                className={cx('item-row', dnd.dragId === it.id && 'dragging', dnd.overId === it.id && 'drag-over', !it.version_id && it.required && 'missing', it.locked && 'locked')}
                {...dnd.rowProps(it.id)}
                style={focusLabel === it.label ? { boxShadow: '0 0 0 3px rgba(217,119,87,0.25)' } : undefined}
              >
                <span className="drag-handle" title="拖动排序" {...dnd.handleProps(it.id)}><GripVertical size={15} /></span>
                <span className="dim small" style={{ width: 18 }}>{i + 1}</span>
                <div className="grow" style={{ minWidth: 0 }}>
                  <div className="row wrap" style={{ gap: 6 }}>
                    <b>{it.label}</b>
                    <Tag tone={it.required ? 'accent' : ''}>{it.required ? '必交' : '选交'}</Tag>
                    {it.locked && <Tag tone="warn"><Lock size={11} /> 锁定首页</Tag>}
                    {it.format_req && <Tag outline>{it.format_req}</Tag>}
                    {it.max_pages && <Tag outline>限 {it.max_pages} 页</Tag>}
                    {it.max_size_mb && <Tag outline>限 {it.max_size_mb} MB</Tag>}
                    {it.page_range && <Tag outline>页码 {it.page_range}</Tag>}
                    {it.naming_rule && <Tag outline>命名 {it.naming_rule}</Tag>}
                  </div>
                  <div className="small muted" style={{ marginTop: 3 }}>
                    {it.version_id ? (
                      <>
                        <span className={cx('file-icon', it.ext === '.pdf' ? 'pdf' : it.ext === '.docx' ? 'docx' : '')} style={{ display: 'inline-flex', width: 22, height: 22, fontSize: 9, marginRight: 6, verticalAlign: -6 }}>{it.ext?.replace('.', '')}</span>
                        {it.original_name} · {fmtSize(it.size)}{it.page_count ? ` · ${it.page_count} 页` : ''} · 第 {it.version_no} 版
                        {it.scope_type === 'dedicated' && <Tag tone="accent" >专用：{it.scope_label}</Tag>}
                        {it.has_newer_version && <Tag tone="warn">材料库有更新版本</Tag>}
                        {it.ext === '.docx' && !it.converted && <button className="btn-link" onClick={() => convertItem(it)}>转换为 PDF</button>}
                      </>
                    ) : (
                      <span style={{ color: it.required ? 'var(--err)' : 'var(--warn)' }}>{it.required ? '尚未选择文件（必交）' : '尚未选择文件（选交）'}</span>
                    )}
                  </div>
                </div>
                <span className="page-chip" title="在合成 PDF 中的起始页">{pg ? `第 ${pg} 页` : '—'}</span>
                <div className="row" style={{ gap: 4 }}>
                  <button className="btn sm" onClick={() => setPickerFor({ itemId: it.id })}>{it.version_id ? '更换' : '选择'}</button>
                  <button className="btn sm" onClick={() => setUploadFor({ item: it, mode: 'new' })} title="上传新文件">补传</button>
                  {it.version_id && <button className="btn sm" onClick={() => setUploadFor({ item: it, mode: 'version' })} title="为这份材料上传新版本，只影响本申请">换版本</button>}
                  <button className="btn sm ghost" onClick={() => setEditing(it)} title="编辑院方要求">要求</button>
                  <button className="btn icon sm ghost" onClick={() => removeItem(it)} title="从清单移除"><X size={13} /></button>
                </div>
              </div>
            )
          })
        )}
      </div>

      {pickerFor && (
        <PickerModal
          appId={app.id}
          itemId={pickerFor.itemId}
          onClose={() => setPickerFor(null)}
          onDone={async () => {
            setPickerFor(null)
            await reload()
            setPreview(await api(`/api/applications/${app.id}/preview`, { method: 'POST' }))
            refresh()
          }}
        />
      )}
      {editing && <ItemEditor item={editing} busy={busy} onClose={() => setEditing(null)} onSave={(body) => saveItem(editing, body)} />}
      {uploadFor && (
        <UploadModal
          app={app}
          item={uploadFor.item}
          mode={uploadFor.mode}
          onClose={() => setUploadFor(null)}
          onDone={async () => {
            setUploadFor(null)
            await reload()
            setPreview(await api(`/api/applications/${app.id}/preview`, { method: 'POST' }))
            refresh()
          }}
        />
      )}
    </div>
  )
}

function PickerModal({ appId, itemId, onClose, onDone }: { appId: number; itemId?: number; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const [q, setQ] = useState('')
  const [list, setList] = useState<any[]>([])
  const [picked, setPicked] = useState<number[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true)
      api(`/api/applications/${appId}/picker?q=${encodeURIComponent(q)}`).then((r) => setList(r.items)).catch((e) => toast.push(e.message, 'err')).finally(() => setLoading(false))
    }, 200)
    return () => clearTimeout(t)
  }, [q, appId])
  const confirm = async () => {
    setBusy(true)
    try {
      if (itemId) {
        const m = list.find((x) => x.id === picked[0])
        if (!m) return
        await api(`/api/applications/${appId}/items/${itemId}`, { method: 'PATCH', body: { material_id: m.id, version_id: m.version_id } })
        toast.push('已选择材料', 'ok')
      } else {
        for (const id of picked) {
          const m = list.find((x) => x.id === id)
          if (m) await api(`/api/applications/${appId}/items`, { body: { material_id: m.id, label: m.name, required: true } })
        }
        toast.push(`已加入 ${picked.length} 项`, 'ok')
      }
      onDone()
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal open title={itemId ? '更换材料' : '从材料库选择'} wide onClose={onClose} footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn primary" onClick={confirm} disabled={!picked.length || busy}>{busy ? '处理中…' : itemId ? '确定' : `加入 ${picked.length} 项`}</button></>}>
      <div className="row" style={{ marginBottom: 10 }}>
        <input className="input" autoFocus placeholder="搜索材料名称、文件名或正文…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <Callout tone="plain">这里只列出通用材料和本申请有权使用的专用材料。其他学校的专用材料不会出现。</Callout>
      <div className="stack" style={{ marginTop: 10, maxHeight: 380, overflowY: 'auto' }}>
        {loading ? (
          <Loading />
        ) : list.length === 0 ? (
          <Empty title="没有可用材料" desc="到“材料库”导入，或使用“补传”直接上传。" />
        ) : (
          list.map((m) => (
            <label key={m.id} className={cx('list-item', picked.includes(m.id) && 'selected')} style={{ alignItems: 'center' }}>
              <input
                type={itemId ? 'radio' : 'checkbox'}
                name="pick"
                checked={picked.includes(m.id)}
                onChange={() => setPicked(itemId ? [m.id] : picked.includes(m.id) ? picked.filter((x) => x !== m.id) : [...picked, m.id])}
                style={{ accentColor: 'var(--accent)' }}
              />
              <div className="grow">
                <div className="list-title">{m.name}</div>
                <div className="list-meta">
                  <Tag>{m.category}</Tag>
                  <span>{m.file_name}</span>
                  <span>{fmtSize(m.size)}</span>
                  {m.page_count ? <span>{m.page_count} 页</span> : null}
                  <Tag tone={m.scope_type === 'dedicated' ? 'accent' : ''}>{m.scope_type === 'dedicated' ? `专用：${m.scope_label}` : '通用'}</Tag>
                </div>
              </div>
            </label>
          ))
        )}
      </div>
    </Modal>
  )
}

function ItemEditor({ item, busy, onClose, onSave }: { item: AppItem; busy: boolean; onClose: () => void; onSave: (body: any) => void }) {
  const [f, setF] = useState({ label: item.label, required: item.required, format_req: item.format_req || '', naming_rule: item.naming_rule || '', max_size_mb: item.max_size_mb ? String(item.max_size_mb) : '', max_pages: item.max_pages ? String(item.max_pages) : '', page_range: item.page_range || '', locked: item.locked, note: item.note || '' })
  const set = (k: string, v: any) => setF((s) => ({ ...s, [k]: v }))
  return (
    <Modal
      open
      title={`编辑要求：${item.label}`}
      onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn primary" disabled={busy} onClick={() => onSave({ label: f.label, required: f.required, format_req: f.format_req, naming_rule: f.naming_rule, max_size_mb: f.max_size_mb ? Number(f.max_size_mb) : null, max_pages: f.max_pages ? Number(f.max_pages) : null, page_range: f.page_range, locked: f.locked, note: f.note })}>保存</button></>}
    >
      <div className="form-grid">
        <Field label="材料名称"><input className="input" value={f.label} onChange={(e) => set('label', e.target.value)} /></Field>
        <Field label="是否必交"><label className="checkbox"><input type="checkbox" checked={f.required} onChange={(e) => set('required', e.target.checked)} />必交</label></Field>
        <Field label="格式要求"><input className="input" value={f.format_req} onChange={(e) => set('format_req', e.target.value)} placeholder="如 PDF" /></Field>
        <Field label="大小上限（MB）"><input className="input" value={f.max_size_mb} onChange={(e) => set('max_size_mb', e.target.value)} inputMode="decimal" placeholder="如 10" /></Field>
        <Field label="页数上限"><input className="input" value={f.max_pages} onChange={(e) => set('max_pages', e.target.value)} inputMode="numeric" placeholder="如 5" /></Field>
        <Field label="只取指定页" hint="如 1 或 1-2,5；留空表示全部。"><input className="input" value={f.page_range} onChange={(e) => set('page_range', e.target.value)} placeholder="1-2,5" /></Field>
        <Field label="命名规则（留空用申请默认）" full hint="可用占位符：{序号} {材料名} {姓名} {学校} {学院} {方向} {批次} {年度}"><input className="input" value={f.naming_rule} onChange={(e) => set('naming_rule', e.target.value)} placeholder="{序号}_{材料名}_{姓名}_{学校}" /></Field>
        <Field label="锁定为第一页" full hint="院方要求申请表等材料必须是第一页时勾选。锁定后其他材料不能排到它前面。"><label className="checkbox"><input type="checkbox" checked={f.locked} onChange={(e) => set('locked', e.target.checked)} />锁定为第一页</label></Field>
        <Field label="备注" full><input className="input" value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
      </div>
    </Modal>
  )
}

function UploadModal({ app, item, mode, onClose, onDone }: { app: Application; item: AppItem; mode: 'new' | 'version'; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState(item.label)
  const [category, setCategory] = useState(item.material_category || item.note || '其他')
  const [scope, setScope] = useState<'dedicated' | 'general'>('dedicated')
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    if (!file) return
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      if (mode === 'version') {
        fd.append('as_new_version', '1')
        fd.append('note', `为「${app.school_name}${app.college_name}」替换`)
      } else {
        fd.append('name', name)
        fd.append('category', category)
        fd.append('scope_type', scope)
      }
      fd.append('sync', '1')
      await upload(`/api/applications/${app.id}/items/${item.id}/upload`, fd)
      toast.push(mode === 'version' ? '已上传新版本，本申请已切换到新版本' : '已上传并关联到本申请', 'ok')
      onDone()
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal open title={mode === 'version' ? `替换版本：${item.material_name || item.label}` : `补传：${item.label}`} onClose={onClose} footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn primary" onClick={submit} disabled={!file || busy}>{busy ? '上传中…' : '上传'}</button></>}>
      <div className="stack">
        <input type="file" onChange={(e) => setFile(e.target.files?.[0] || null)} accept=".pdf,.docx,.txt,.csv,.xlsx,.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp" />
        {mode === 'version' ? (
          <Callout tone="plain">新版本只用于本申请；其他引用这份材料的申请仍然使用它们各自的版本。</Callout>
        ) : (
          <>
            <Field label="材料名称"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="类别"><select className="select" value={category} onChange={(e) => setCategory(e.target.value)}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="使用范围">
              <Segmented options={[{ key: 'dedicated', label: `仅限 ${app.school_name}` }, { key: 'general', label: '通用' }]} value={scope} onChange={(v) => setScope(v as any)} />
              <div className="small dim" style={{ marginTop: 4 }}>{scope === 'dedicated' ? `绑定到 ${app.school_name} · ${app.college_name} · ${app.program_name}，不会出现在其他学校的选材器里。` : '通用材料可以用于任何申请。'}</div>
            </Field>
          </>
        )}
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 排版预览

function PreviewTab({ app, reload, setTab }: { app: Application; reload: () => Promise<any>; setTab: (t: TabKey) => void }) {
  const toast = useToast()
  const [layout, setLayout] = useState<Layout>(app.layout)
  const [items, setItems] = useState<AppItem[]>(app.items)
  const [info, setInfo] = useState<PreviewInfo | null>(null)
  const [building, setBuilding] = useState(false)
  const [error, setError] = useState('')
  const timer = useRef<any>(null)
  useEffect(() => {
    setLayout(app.layout)
    setItems(app.items)
  }, [app.id])
  useEffect(() => setItems(app.items), [app.items])

  const build = useCallback(async () => {
    setBuilding(true)
    setError('')
    try {
      // 先让桌面排版引擎转换 DOCX（质量更好），不可用时由后端简化转换
      for (const it of app.items) {
        if (it.ext === '.docx' && it.version_id && !it.converted && it.file_path && hasShell) {
          const dst = it.file_path.replace(/[^/\\]+$/, 'converted.pdf')
          const res = await convertDocx(it.file_path, dst)
          if (res.ok) await api(`/api/materials/${it.material_id}/versions/${it.version_id}/convert`, { body: { pdf_path: dst } })
        }
      }
      const r = await api(`/api/applications/${app.id}/preview`, { method: 'POST' })
      setInfo(r)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBuilding(false)
    }
  }, [app.id, app.items])

  useEffect(() => {
    build()
  }, [build])

  const saveLayout = (next: Layout, immediate = false) => {
    setLayout(next)
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      try {
        await api(`/api/applications/${app.id}`, { method: 'PATCH', body: { layout: next } })
        await build()
      } catch (e: any) {
        toast.push(e.message, 'err')
      }
    }, immediate ? 50 : 650)
  }
  const reorder = async (ids: number[]) => {
    const prev = items
    setItems(ids.map((id) => items.find((i) => i.id === id)!))
    try {
      const r = await api(`/api/applications/${app.id}/items/order`, { method: 'PUT', body: { ids } })
      setItems(r.application.items)
      await build()
      toast.push('顺序已保存，目录和页码已同步更新', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
      setItems(prev)
    }
  }
  const dnd = useDragList(items, reorder)
  const upd = (path: string, value: any) => {
    const next: any = JSON.parse(JSON.stringify(layout))
    const keys = path.split('.')
    let o = next
    for (let i = 0; i < keys.length - 1; i++) o = o[keys[i]]
    o[keys[keys.length - 1]] = value
    saveLayout(next)
  }
  const pickLogo = async () => {
    const p = await chooseImage()
    if (p) upd('cover.logo_path', p)
  }
  const pageOf = (id: number) => info?.items.find((i) => i.item_id === id)
  const issues = info?.validation || []

  return (
    <div className="layout-panel resizable-grid">
        <ResizeHandle pane="layout" />
      <div className="stack">
        <div className="card">
          <div className="card-title">
            <span className="grow">材料顺序</span>
            <button className="btn sm ghost" onClick={() => setTab('items')}><Settings2 size={13} /> 编辑清单</button>
          </div>
          {items.map((it, i) => {
            const p = pageOf(it.id)
            return (
              <div key={it.id} className={cx('item-row', dnd.dragId === it.id && 'dragging', dnd.overId === it.id && 'drag-over')} {...dnd.rowProps(it.id)} style={{ padding: '7px 10px' }}>
                <span className="drag-handle" {...dnd.handleProps(it.id)}><GripVertical size={14} /></span>
                <span className="dim small" style={{ width: 16 }}>{i + 1}</span>
                <span className="grow truncate" title={it.label}>{it.label}{it.locked && <Lock size={11} style={{ marginLeft: 4, verticalAlign: -1 }} />}</span>
                <span className={cx('page-chip', !p?.start_page && 'dim')} title={p?.start_page ? `起始页 ${p.start_page}，共 ${p.page_count} 页` : '未进入合成'}>
                  {p?.start_page ? `第 ${p.start_page} 页` : it.version_id ? '…' : '缺'}
                </span>
              </div>
            )
          })}
          {items.length === 0 && <div className="small dim">清单为空。</div>}
        </div>

        <div className="card">
          <div className="card-title"><span className="grow">封面</span><Switch checked={layout.cover.enabled} onChange={(v) => upd('cover.enabled', v)} label="封面开关" /></div>
          {layout.cover.enabled && (
            <>
              <Field label="标题"><input className="input sm" value={layout.cover.title} onChange={(e) => upd('cover.title', e.target.value)} /></Field>
              <div className="row wrap" style={{ gap: 10, margin: '10px 0' }}>
                {COVER_FIELDS.map(([k, label]) => (
                  <label className="checkbox" key={k}><input type="checkbox" checked={!!layout.cover.fields[k]} onChange={(e) => upd(`cover.fields.${k}`, e.target.checked)} />{label}</label>
                ))}
              </div>
              {(layout.cover.custom || []).map((c, i) => (
                <div className="row" key={i} style={{ marginBottom: 6 }}>
                  <input className="input sm" style={{ width: 110 }} value={c.label} placeholder="字段名" onChange={(e) => { const next = { ...layout, cover: { ...layout.cover, custom: layout.cover.custom.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) } }; saveLayout(next) }} />
                  <input className="input sm grow" value={c.value} placeholder="内容" onChange={(e) => { const next = { ...layout, cover: { ...layout.cover, custom: layout.cover.custom.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) } }; saveLayout(next) }} />
                  <button className="btn icon sm ghost" onClick={() => upd('cover.custom', layout.cover.custom.filter((_, j) => j !== i))}><X size={13} /></button>
                </div>
              ))}
              <div className="row">
                <button className="btn sm" onClick={() => upd('cover.custom', [...(layout.cover.custom || []), { label: '', value: '' }])}><Plus size={12} /> 自定义字段</button>
                <button className="btn sm" onClick={pickLogo}><ImageIcon size={12} /> {layout.cover.logo_path ? '更换校徽' : '添加校徽'}</button>
                {layout.cover.logo_path && <button className="btn sm ghost" onClick={() => upd('cover.logo_path', '')}>移除</button>}
              </div>
              {!hasShell && <div className="small dim" style={{ marginTop: 6 }}>校徽选择需要桌面外壳。</div>}
            </>
          )}
        </div>

        <div className="card">
          <div className="card-title"><span className="grow">目录</span><Switch checked={layout.toc.enabled} onChange={(v) => upd('toc.enabled', v)} label="目录开关" /></div>
          {layout.toc.enabled && <Field label="目录标题"><input className="input sm" value={layout.toc.title} onChange={(e) => upd('toc.title', e.target.value)} /></Field>}
        </div>

        <div className="card">
          <div className="card-title"><span className="grow">页眉</span><Switch checked={layout.header.enabled} onChange={(v) => upd('header.enabled', v)} label="页眉开关" /></div>
          {layout.header.enabled && <Field label="页眉文字（留空自动生成）"><input className="input sm" value={layout.header.text} onChange={(e) => upd('header.text', e.target.value)} placeholder="学校 学院 批次申请材料 · 姓名" /></Field>}
        </div>

        <div className="card">
          <div className="card-title"><span className="grow">页脚</span><Switch checked={layout.footer.enabled} onChange={(v) => upd('footer.enabled', v)} label="页脚开关" /></div>
          {layout.footer.enabled && <Field label="页脚文字（留空自动生成）"><input className="input sm" value={layout.footer.text} onChange={(e) => upd('footer.text', e.target.value)} placeholder="本科院校 专业 姓名" /></Field>}
        </div>

        <div className="card">
          <div className="card-title"><span className="grow">页码</span><Switch checked={layout.page_number.enabled} onChange={(v) => upd('page_number.enabled', v)} label="页码开关" /></div>
          {layout.page_number.enabled && (
            <>
              <div className="grid-2">
                <Field label="起始页码"><input className="input sm" value={layout.page_number.start} onChange={(e) => upd('page_number.start', Math.max(0, Number(e.target.value) || 0))} inputMode="numeric" /></Field>
                <Field label="位置">
                  <select className="select sm" value={layout.page_number.position} onChange={(e) => upd('page_number.position', e.target.value)}>
                    <option value="bottom-center">页脚居中</option>
                    <option value="bottom-right">页脚右侧</option>
                    <option value="bottom-left">页脚左侧</option>
                    <option value="top-right">页眉右侧</option>
                  </select>
                </Field>
              </div>
              <div className="row wrap" style={{ gap: 14, marginTop: 8 }}>
                <label className="checkbox"><input type="checkbox" checked={layout.page_number.cover_counted} onChange={(e) => upd('page_number.cover_counted', e.target.checked)} />封面计入页码</label>
                <label className="checkbox"><input type="checkbox" checked={layout.page_number.show_on_cover} onChange={(e) => upd('page_number.show_on_cover', e.target.checked)} />封面显示页码</label>
              </div>
              <div className="small dim" style={{ marginTop: 6 }}>默认按物理页计算：封面是第 1 页，目录是第 2 页，第一份材料从第 3 页开始。</div>
            </>
          )}
        </div>
      </div>

      <div>
        <div className="card" style={{ padding: '12px 16px', marginBottom: 12 }}>
          <div className="row wrap">
            <b>实时预览</b>
            {info && <span className="muted small">共 {info.page_count} 页（封面 {info.cover_pages} + 目录 {info.toc_pages} + 材料 {info.page_count - info.cover_pages - info.toc_pages}）</span>}
            <span className="grow" />
            {building && <span className="small dim"><span className="spinner" /> 正在合成…</span>}
            <button className="btn sm" onClick={build} disabled={building}><RefreshCw size={13} /> 刷新预览</button>
          </div>
          {error && <div className="issue error" style={{ marginTop: 8 }}>{error}</div>}
          {issues.length > 0 && (
            <div style={{ marginTop: 10 }}>
              {issues.map((iss, i) => (
                <div key={i} className={cx('issue', iss.level)}>
                  <span className="grow">{iss.message}</span>
                  {iss.fix?.type === 'layout' && <button className="btn sm" onClick={() => setTab('items')}>调整清单</button>}
                  {iss.fix?.type === 'picker' && <button className="btn sm" onClick={() => setTab('items')}>去补齐</button>}
                  {iss.fix?.type === 'item' && <button className="btn sm" onClick={() => setTab('items')}>去调整</button>}
                </div>
              ))}
            </div>
          )}
        </div>
        {info && <PdfViewer key={info.hash} src={fileUrl(info.file)} mode="scroll" width={640} />}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- 导出

function ExportTab({ app, reload, setTab }: { app: Application; reload: () => Promise<any>; setTab: (t: TabKey) => void }) {
  const toast = useToast()
  const [mode, setMode] = useState<'pdf' | 'originals_zip' | 'pdf_zip'>('pdf')
  const [check, setCheck] = useState<any>(null)
  const [history, setHistory] = useState<any[]>([])
  const [busy, setBusy] = useState(false)
  const loadHistory = useCallback(() => {
    api(`/api/applications/${app.id}/exports`).then((r) => setHistory(r.items)).catch(() => {})
  }, [app.id])
  const runCheck = useCallback(async () => {
    try {
      const r = await api(`/api/applications/${app.id}/export`, { body: { mode, check_only: true } })
      setCheck(r)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }, [app.id, mode])
  useEffect(() => {
    runCheck()
    loadHistory()
  }, [runCheck, loadHistory])

  const doExport = async () => {
    setBusy(true)
    try {
      const r = await api(`/api/applications/${app.id}/export`, { body: { mode } })
      setCheck(r)
      toast.push(r.reused_preview ? '已导出：使用你最后预览的版本' : '已导出：预览已过期，已按当前内容重新合成', 'ok')
      loadHistory()
    } catch (e: any) {
      if (e.data?.validation) setCheck({ ...e.data, ok: false })
      toast.push(e.message, 'err')
    } finally {
      setBusy(false)
    }
  }
  const saveAs = async (ex: any) => {
    const dest = await saveFile(ex.file_name)
    if (!dest) {
      if (!hasShell) window.open(fileUrl(`/api/exports/${ex.id}/download`), '_blank')
      return
    }
    try {
      await api(`/api/exports/${ex.id}/save-as`, { body: { dest } })
      toast.push('已保存到你选择的位置', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const issues = check?.validation || []
  const errors = issues.filter((i: Issue) => i.level === 'error')

  return (
    <div className="stack">
      <div className="card">
        <div className="card-title">导出方式</div>
        <div className="grid-3">
          {([
            ['pdf', '合成单一 PDF', '按排版预览合成一份 PDF，页眉、页脚、页码和目录与预览一致。'],
            ['originals_zip', '原件按规则命名打包', '不改动原件，只按命名规则重命名后打成 ZIP。'],
            ['pdf_zip', '合成 PDF 再压成 ZIP', '先合成一份 PDF，再放进 ZIP，便于上传到报名系统。'],
          ] as const).map(([k, title, desc]) => (
            <div key={k} className={cx('list-item', mode === k && 'selected')} onClick={() => setMode(k)} style={{ alignItems: 'flex-start' }}>
              <input type="radio" name="mode" checked={mode === k} onChange={() => setMode(k)} style={{ marginTop: 4, accentColor: 'var(--accent)' }} />
              <div className="grow">
                <div className="list-title">{title}</div>
                <div className="small muted">{desc}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn" onClick={runCheck}><Eye size={14} /> 检查目录结构与文件名</button>
          <span className="grow" />
          <button className="btn primary" onClick={doExport} disabled={busy || errors.length > 0}><Download size={14} /> {busy ? '正在导出…' : '导出'}</button>
        </div>
        {errors.length > 0 && <div className="small" style={{ color: 'var(--err)', marginTop: 8 }}>有 {errors.length} 个问题需要先修正，修正后才能导出。</div>}
      </div>

      {check && (
        <div className="card">
          <div className="card-title">
            <span className="grow">导出前检查</span>
            {check.valid ? <Tag tone="ok"><Check size={12} /> 可以导出</Tag> : <Tag tone="err">需要修正</Tag>}
            {check.reused_preview && <Tag>与最近一次预览一致</Tag>}
          </div>
          {issues.map((iss: Issue, i: number) => (
            <div key={i} className={cx('issue', iss.level)}>
              <span className="grow">{iss.message}</span>
              {iss.fix?.label && <button className="btn sm" onClick={() => setTab(iss.fix.type === 'layout' || iss.fix.type === 'order' ? 'preview' : 'items')}>{iss.fix.label}</button>}
            </div>
          ))}
          <div className="section-title">最终文件</div>
          {check.files?.length ? (
            <div className="mono" style={{ background: 'var(--surface-2)', borderRadius: 8, padding: '10px 14px' }}>
              {check.files.map((f: any, i: number) => (
                <div key={i} className="row" style={{ padding: '3px 0' }}>
                  <FileText size={13} />
                  <span className="grow truncate" title={f.path}>{f.path}</span>
                  <span className="dim">{fmtSize(f.size)}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="small dim">没有可导出的文件。</div>
          )}
          {check.page_count && <div className="small muted" style={{ marginTop: 8 }}>合成 PDF 共 {check.page_count} 页。</div>}
        </div>
      )}

      <div className="card">
        <div className="card-title">导出记录</div>
        {history.length === 0 ? (
          <div className="small dim">还没有导出过。</div>
        ) : (
          <table className="table">
            <thead><tr><th>时间</th><th>方式</th><th>文件</th><th>页数</th><th>材料项</th><th></th></tr></thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.id}>
                  <td className="nowrap">{fmtDateTime(h.created_at)}</td>
                  <td>{h.mode === 'pdf' ? '合成 PDF' : h.mode === 'originals_zip' ? '原件 ZIP' : 'PDF ZIP'}</td>
                  <td className="truncate" style={{ maxWidth: 260 }} title={h.file_name}>{h.file_name}{!h.exists && <Tag tone="warn">文件已不在原位置</Tag>}</td>
                  <td>{h.page_count || '—'}</td>
                  <td>{h.item_count}</td>
                  <td className="nowrap"><button className="btn sm" onClick={() => saveAs(h)} disabled={!h.exists}><Save size={12} /> 另存为</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- 时间线

function TimelineTab({ app, reload }: { app: Application; reload: () => Promise<any> }) {
  const toast = useToast()
  const [events, setEvents] = useState<any[]>([])
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState('提交材料')
  const [title, setTitle] = useState('')
  const [when, setWhen] = useState('')
  const [official, setOfficial] = useState(true)
  const load = useCallback(() => {
    api(`/api/events?application_id=${app.id}&include_done=1`).then((r) => setEvents(r.items)).catch(() => {})
  }, [app.id])
  useEffect(() => {
    load()
  }, [load])
  const add = async () => {
    if (!when) {
      toast.push('请选择时间', 'err')
      return
    }
    try {
      await api('/api/events', { body: { application_id: app.id, kind, title: title || `${app.school_name}${app.college_name} ${kind}`, starts_at: when, is_official: official } })
      setOpen(false)
      setTitle('')
      load()
      reload()
      toast.push('已添加节点', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const toggleDone = async (e: any) => {
    try {
      await api(`/api/events/${e.id}`, { method: 'PATCH', body: { done: !e.done } })
      load()
    } catch (err: any) {
      toast.push(err.message, 'err')
    }
  }
  const sorted = [...events].sort((a, b) => a.starts_at.localeCompare(b.starts_at))
  return (
    <div className="card">
      <div className="card-title">
        <span className="grow">时间线</span>
        <button className="btn sm primary" onClick={() => { setWhen(toLocalInput(app.deadline ? `${app.deadline}T09:00` : undefined)); setOpen(true) }}><Plus size={13} /> 添加节点</button>
      </div>
      {sorted.length === 0 ? (
        <Empty title="还没有节点" desc="添加报名、提交材料、笔试、面试、复试或待录取确认等节点。" />
      ) : (
        <div className="timeline">
          {sorted.map((e) => (
            <div key={e.id} className={cx('tl-item', e.done && 'done', !e.is_official && 'personal')}>
              <div className="row">
                <input type="checkbox" checked={e.done} onChange={() => toggleDone(e)} style={{ accentColor: 'var(--accent)' }} />
                <b style={e.done ? { textDecoration: 'line-through', color: 'var(--text-3)' } : undefined}>{e.title}</b>
                <Tag tone={e.is_official ? 'err' : 'info'}>{e.is_official ? '院方截止时间' : '个人计划时间'}</Tag>
                <span className="grow" />
                <span className="small muted nowrap"><Calendar size={12} style={{ verticalAlign: -2 }} /> {fmtDateTime(e.starts_at)}</span>
              </div>
              <div className="small muted" style={{ paddingLeft: 22 }}>
                {e.kind}
                {e.remind_offsets?.length ? ` · 提前 ${e.remind_offsets.map((m: number) => (m >= 1440 ? `${m / 1440} 天` : m >= 60 ? `${m / 60} 小时` : `${m} 分钟`)).join('、')} 提醒` : ''}
                {e.note ? ` · ${e.note}` : ''}
              </div>
            </div>
          ))}
        </div>
      )}
      <Modal open={open} title="添加节点" onClose={() => setOpen(false)} footer={<><button className="btn" onClick={() => setOpen(false)}>取消</button><button className="btn primary" onClick={add}>添加</button></>}>
        <div className="stack">
          <Field label="类型">
            <select className="select" value={kind} onChange={(e) => setKind(e.target.value)}>{['报名开始', '报名截止', '提交材料', '笔试', '面试', '复试', '待录取确认', '个人计划'].map((k) => <option key={k}>{k}</option>)}</select>
          </Field>
          <Field label="标题（留空自动生成）"><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
          <Field label="时间"><input className="input" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></Field>
          <Field label="时间性质"><Segmented options={[{ key: 'official', label: '院方截止时间' }, { key: 'personal', label: '个人计划时间' }]} value={official ? 'official' : 'personal'} onChange={(v) => setOfficial(v === 'official')} /></Field>
        </div>
      </Modal>
    </div>
  )
}

export function _unused() {
  return [Upload]
}

import { usePages } from '../components/Paging'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { FileText, Plus, Search, Trash2, Upload, X } from 'lucide-react'
import { api, fetchBuffer, fileUrl, upload } from '../lib/api'
import { convertDocx } from '../lib/bridge'
import { cx, extKind, fmtDateTime, fmtSize } from '../lib/format'
import type { Material, MaterialVersion } from '../lib/types'
import { Callout, Confirm, Empty, Field, Loading, Modal, Segmented, Tabs, Tag, useToast } from '../components/ui'
import { PdfViewer, usePanel } from '../components/PdfViewer'
import { useApp } from '../state'
import { AskAiButton } from '../components/AskAiButton'

// ---------------------------------------------------------------- 类型与常量

type Tab = 'general' | 'dedicated'

type ProgramNode = { id: number; name: string }
type CollegeNode = { id: number; name: string; programs: ProgramNode[] }
type SchoolNode = { id: number; name: string; colleges: CollegeNode[] }

type ScopeRow = { school_id: string; college_id: string; program_id: string }
type MaterialScope = {
  school_id: number
  college_id?: number | null
  program_id?: number | null
  school_name: string
  college_name?: string | null
  program_name?: string | null
}
type MaterialDetail = Omit<Material, 'scopes'> & { scopes: MaterialScope[] }
type TextInfo = {
  material_id: number
  version_id: number
  name: string
  original_name: string
  text: string
  truncated: boolean
  text_len: number
  ocr_used: boolean
}
type UploadState = 'pending' | 'uploading' | 'done' | 'error'
type ImportRow = {
  key: string
  file: File
  name: string
  category: string
  scopeType: Tab
  scopes: ScopeRow[]
  notes: string
  status: UploadState
  error: string
}

const EMPTY_SCOPE: ScopeRow = { school_id: '', college_id: '', program_id: '' }
const SCOPE_OPTIONS: { key: Tab; label: string }[] = [
  { key: 'general', label: '通用' },
  { key: 'dedicated', label: '专用' },
]
const CATEGORY_RULES: [string, string][] = [
  ['成绩单', '成绩单'],
  ['排名', '排名证明'],
  ['个人陈述', '个人陈述'],
  ['自述', '个人陈述'],
  ['简历', '简历'],
  ['推荐信', '推荐信'],
  ['英语', '英语成绩'],
  ['六级', '英语成绩'],
  ['四级', '英语成绩'],
  ['雅思', '英语成绩'],
  ['托福', '英语成绩'],
  ['获奖', '获奖证书'],
  ['竞赛', '获奖证书'],
  ['科研', '科研证明'],
  ['论文', '科研证明'],
  ['专利', '科研证明'],
  ['身份证', '身份证明'],
  ['学生证', '身份证明'],
  ['申请表', '申请表'],
  ['报名表', '申请表'],
]
const SCOPE_NOTE = '专用材料只会在绑定学校的申请里出现，不会出现在通用材料库、其他学校的搜索结果或选材器中。'

// ---------------------------------------------------------------- 小工具

function extOf(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i).toLowerCase() : ''
}

function stripExt(name: string): string {
  return name.replace(/\.[^./\\]+$/, '')
}

function iconLabel(ext: string): string {
  if (extKind(ext) === 'img') return 'IMG'
  return (ext.replace('.', '').toUpperCase() || 'FILE').slice(0, 4)
}

function guessCategory(name: string): string {
  for (const [kw, cat] of CATEGORY_RULES) if (name.includes(kw)) return cat
  return '其他'
}

function cleanScopes(rows: ScopeRow[]): { school_id: number; college_id?: number; program_id?: number }[] {
  const seen = new Set<string>()
  const out: { school_id: number; college_id?: number; program_id?: number }[] = []
  for (const r of rows) {
    if (!r.school_id) continue
    const key = `${r.school_id}/${r.college_id}/${r.program_id}`
    if (seen.has(key)) continue
    seen.add(key)
    const s: { school_id: number; college_id?: number; program_id?: number } = { school_id: Number(r.school_id) }
    if (r.college_id) s.college_id = Number(r.college_id)
    if (r.program_id) s.program_id = Number(r.program_id)
    out.push(s)
  }
  return out
}

function scopesToRows(scopes: MaterialScope[] | undefined): ScopeRow[] {
  const rows = (scopes || []).map((s) => ({
    school_id: String(s.school_id),
    college_id: s.college_id ? String(s.college_id) : '',
    program_id: s.program_id ? String(s.program_id) : '',
  }))
  return rows.length ? rows : [{ ...EMPTY_SCOPE }]
}

// ---------------------------------------------------------------- 范围选择器

function ScopeEditor({
  tree,
  rows,
  onChange,
  loading,
}: {
  tree: SchoolNode[]
  rows: ScopeRow[]
  onChange: (rows: ScopeRow[]) => void
  loading?: boolean
}) {
  const patch = (i: number, next: Partial<ScopeRow>) => {
    onChange(
      rows.map((r, idx) => {
        if (idx !== i) return r
        const merged = { ...r, ...next }
        if ('school_id' in next) {
          merged.college_id = ''
          merged.program_id = ''
        } else if ('college_id' in next) {
          merged.program_id = ''
        }
        return merged
      })
    )
  }
  return (
    <div className="stack" style={{ gap: 8 }}>
      {rows.map((r, i) => {
        const school = tree.find((s) => String(s.id) === r.school_id)
        const colleges = school?.colleges || []
        const programs = colleges.find((c) => String(c.id) === r.college_id)?.programs || []
        return (
          <div className="row wrap" key={i} style={{ gap: 6 }}>
            <select
              className="select sm"
              style={{ flex: '1 1 110px' }}
              value={r.school_id}
              aria-label="学校"
              onChange={(e) => patch(i, { school_id: e.target.value })}
            >
              <option value="">{loading ? '正在载入学校…' : '选择学校（必填）'}</option>
              {tree.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.name}
                </option>
              ))}
            </select>
            <select
              className="select sm"
              style={{ flex: '1 1 110px' }}
              value={r.college_id}
              aria-label="学院"
              disabled={!r.school_id}
              onChange={(e) => patch(i, { college_id: e.target.value })}
            >
              <option value="">学院（可不选）</option>
              {colleges.map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.name}
                </option>
              ))}
            </select>
            <select
              className="select sm"
              style={{ flex: '1 1 110px' }}
              value={r.program_id}
              aria-label="方向"
              disabled={!r.college_id}
              onChange={(e) => patch(i, { program_id: e.target.value })}
            >
              <option value="">方向（可不选）</option>
              {programs.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.name}
                </option>
              ))}
            </select>
            {rows.length > 1 && (
              <button className="btn icon sm ghost" aria-label="移除这一行" title="移除这一行" onClick={() => onChange(rows.filter((_, idx) => idx !== i))}>
                <X size={13} />
              </button>
            )}
          </div>
        )
      })}
      <div>
        <button className="btn sm ghost" onClick={() => onChange([...rows, { ...EMPTY_SCOPE }])}>
          <Plus size={13} /> 再绑定一所学校
        </button>
      </div>
      {!loading && tree.length === 0 && <div className="small dim">还没有学校。可以先在“多校申请”里添加学校，或直接导入通用材料。</div>}
    </div>
  )
}

// ---------------------------------------------------------------- 导入弹窗

function ImportModal({
  files,
  defaultScope,
  tree,
  treeLoading,
  categories,
  onClose,
  onDone,
}: {
  files: File[]
  defaultScope: Tab
  tree: SchoolNode[]
  treeLoading: boolean
  categories: string[]
  onClose: () => void
  onDone: (okCount: number) => void
}) {
  const { push } = useToast()
  const [rows, setRows] = useState<ImportRow[]>(() =>
    files.map((f, i) => ({
      key: `${i}-${f.name}-${f.size}-${f.lastModified}`,
      file: f,
      name: stripExt(f.name),
      category: guessCategory(f.name),
      scopeType: defaultScope,
      scopes: [{ ...EMPTY_SCOPE }],
      notes: '',
      status: 'pending' as UploadState,
      error: '',
    }))
  )
  const [running, setRunning] = useState(false)

  const update = (key: string, patch: Partial<ImportRow>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)))

  const finished = rows.filter((r) => r.status === 'done' || r.status === 'error').length
  const failed = rows.filter((r) => r.status === 'error')

  const run = async (onlyFailed: boolean) => {
    const targets = rows.filter((r) => (onlyFailed ? r.status === 'error' : r.status !== 'done'))
    if (!targets.length) return
    for (const r of targets) {
      if (!r.name.trim()) {
        push(`「${r.file.name}」还没有填写名称`, 'err')
        return
      }
      if (r.scopeType === 'dedicated' && !cleanScopes(r.scopes).length) {
        push(`「${r.file.name}」是专用材料，请至少选择一所学校`, 'err')
        return
      }
    }
    setRunning(true)
    let okCount = 0
    let failCount = 0
    for (const r of targets) {
      update(r.key, { status: 'uploading', error: '' })
      try {
        const form = new FormData()
        form.append('file', r.file)
        form.append('name', r.name.trim())
        form.append('category', r.category)
        form.append('scope_type', r.scopeType)
        form.append('scopes', JSON.stringify(r.scopeType === 'dedicated' ? cleanScopes(r.scopes) : []))
        form.append('notes', r.notes)
        await upload('/api/materials/import', form)
        okCount += 1
        update(r.key, { status: 'done', error: '' })
      } catch (e: any) {
        failCount += 1
        update(r.key, { status: 'error', error: e?.message || '导入失败' })
      }
    }
    setRunning(false)
    onDone(okCount)
    if (failCount === 0) {
      push(`已导入 ${okCount} 份材料，正在本机解析文字内容…`, 'ok')
      onClose()
    } else {
      push(`${okCount} 份导入成功，${failCount} 份失败`, 'err')
    }
  }

  return (
    <Modal
      open
      wide
      title={`导入材料（${rows.length} 份）`}
      onClose={running ? () => {} : onClose}
      footer={
        <>
          <span className="small muted grow">
            已完成 {finished} / {rows.length}
          </span>
          <button className="btn" onClick={onClose} disabled={running}>
            {failed.length ? '关闭' : '取消'}
          </button>
          {failed.length > 0 ? (
            <button className="btn primary" onClick={() => run(true)} disabled={running}>
              {running ? '正在导入…' : `重试失败的 ${failed.length} 份`}
            </button>
          ) : (
            <button className="btn primary" onClick={() => run(false)} disabled={running || rows.every((r) => r.status === 'done')}>
              {running ? '正在导入…' : `导入 ${rows.length} 份`}
            </button>
          )}
        </>
      }
    >
      <div className="stack" style={{ gap: 12 }}>
        <div className="small muted">解析与 OCR 都在本机完成，原件不会离开这台电脑。</div>
        {rows.map((r) => (
          <div className="card" key={r.key} style={{ padding: '14px 16px' }}>
            <div className="row" style={{ marginBottom: 10 }}>
              <div className={cx('file-icon', extKind(extOf(r.file.name)))}>{iconLabel(extOf(r.file.name))}</div>
              <div className="grow">
                <div className="small truncate" title={r.file.name}>
                  {r.file.name}
                </div>
                <div className="small dim">{fmtSize(r.file.size)}</div>
              </div>
              {r.status === 'pending' && (
                <button
                  className="btn icon sm ghost"
                  aria-label="移除这份文件"
                  title="移除这份文件"
                  onClick={() => {
                    const rest = rows.filter((x) => x.key !== r.key)
                    setRows(rest)
                    if (!rest.length) onClose()
                  }}
                  disabled={running}
                >
                  <X size={13} />
                </button>
              )}
              {r.status === 'uploading' && (
                <span className="small dim">
                  <span className="spinner" /> 上传中
                </span>
              )}
              {r.status === 'done' && <Tag tone="ok">已导入</Tag>}
              {r.status === 'error' && <Tag tone="err">失败</Tag>}
            </div>

            <div className="form-grid">
              <Field label="名称">
                <input className="input" value={r.name} onChange={(e) => update(r.key, { name: e.target.value })} disabled={running || r.status === 'done'} />
              </Field>
              <Field label="类别">
                <select className="select" value={r.category} onChange={(e) => update(r.key, { category: e.target.value })} disabled={running || r.status === 'done'}>
                  {Array.from(new Set([...categories, r.category])).map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="范围" full hint={r.scopeType === 'dedicated' ? SCOPE_NOTE : '通用材料可以用于任何申请。'}>
                <Segmented options={SCOPE_OPTIONS} value={r.scopeType} onChange={(v) => update(r.key, { scopeType: v })} />
              </Field>
              {r.scopeType === 'dedicated' && (
                <div className="full">
                  <ScopeEditor tree={tree} rows={r.scopes} onChange={(scopes) => update(r.key, { scopes })} loading={treeLoading} />
                </div>
              )}
              <Field label="备注" full>
                <textarea
                  className="textarea"
                  style={{ minHeight: 54 }}
                  value={r.notes}
                  onChange={(e) => update(r.key, { notes: e.target.value })}
                  placeholder="例如：盖了教务章的版本、仅限某某学校使用"
                  disabled={running || r.status === 'done'}
                />
              </Field>
            </div>

            {r.error && (
              <div className="small" style={{ color: 'var(--err)', marginTop: 8 }}>
                {r.error}
              </div>
            )}
          </div>
        ))}
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 列表项

function MaterialRow({ m, selected, onOpen }: { m: Material; selected: boolean; onOpen: (id: number) => void }) {
  const ext = (m.ext || '').toLowerCase()
  const pending = m.text_status === 'pending'
  const versions = m.versions?.length || 1
  return (
    <div
      className={cx('list-item', selected && 'selected')}
      role="button"
      tabIndex={0}
      onClick={() => onOpen(m.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onOpen(m.id)
        }
      }}
    >
      <div className={cx('file-icon', extKind(ext))}>{iconLabel(ext)}</div>
      <div className="grow">
        <div className="list-title">{m.name}</div>
        <div className="list-meta">
          <Tag>{m.category || '其他'}</Tag>
          {m.file_name && (
            <span className="truncate" style={{ maxWidth: 200 }} title={m.file_name}>
              {m.file_name}
            </span>
          )}
          <span>{fmtSize(m.size)}</span>
          {m.page_count ? <span>{m.page_count} 页</span> : null}
          {m.ocr_used && <Tag tone="info">OCR</Tag>}
          {pending && <Tag tone="warn">解析中…</Tag>}
          <Tag tone={m.scope_type === 'dedicated' ? 'accent' : undefined}>{m.scope_type === 'dedicated' ? `专用：${m.scope_label}` : '通用'}</Tag>
          <span>被 {m.used_by} 个申请使用</span>
          <span>{versions} 个版本</span>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- 详情面板：预览

function Preview({
  m,
  v,
  text,
  textLoading,
  pending,
  convStatus,
  convMethod,
  convPages,
  converting,
  onConvert,
}: {
  m: MaterialDetail
  v: MaterialVersion | null
  text: TextInfo | null
  textLoading: boolean
  pending: boolean
  convStatus: 'idle' | 'checking' | 'ok' | 'unavailable'
  convMethod: string
  convPages: number | null
  converting: boolean
  onConvert: () => void
}) {
  const [imgError, setImgError] = useState(false)
  useEffect(() => {
    setImgError(false)
  }, [v?.id])

  if (!v) return <div className="small dim">这份材料还没有文件。</div>

  const src = fileUrl(`/api/materials/${m.id}/file?version=${v.id}`)
  const kind = extKind(v.ext)

  if (kind === 'pdf') return <PdfViewer src={src} mode="single" width={340} />

  if (kind === 'img') {
    return imgError ? (
      <Callout tone="err">图片载入失败，文件可能已被移动或删除。</Callout>
    ) : (
      <img src={src} alt={v.original_name} style={{ maxWidth: '100%', borderRadius: 8 }} onError={() => setImgError(true)} />
    )
  }

  if (kind === 'docx') {
    return (
      <div className="stack">
        <Callout tone="plain">DOCX 会在合成时转换为 PDF。</Callout>
        <div className="row wrap" style={{ gap: 6 }}>
          <button className="btn sm" onClick={onConvert} disabled={converting}>
            {converting ? '正在转换…' : v.converted_path ? '重新转换为 PDF' : '现在转换为 PDF'}
          </button>
          {convStatus === 'checking' && (
            <span className="small dim">
              <span className="spinner" /> 正在载入转换结果…
            </span>
          )}
        </div>
        {convStatus === 'ok' ? (
          <PdfViewer src={fileUrl(`/api/materials/${m.id}/file?version=${v.id}&converted=1`)} mode="single" width={340} />
        ) : v.converted_path ? (
          <Callout tone="info">
            转换后的 PDF 已生成{convPages ? `（${convPages} 页）` : ''}
            {convMethod === 'simple' ? '，使用简化排版：保留文字与表格，不保留原排版' : ''}。合成申请时会自动使用它；当前预览接口只提供原件，转换结果请在申请合成预览中查看。
          </Callout>
        ) : null}
      </div>
    )
  }

  if (textLoading) return <Loading text="正在读取文字…" />
  if (text?.text) return <div className="raw-text">{text.text}</div>
  return <div className="small dim">{pending ? '正在本机解析文字内容…' : '没有解析出文字内容。'}</div>
}

// ---------------------------------------------------------------- 详情面板

function MaterialPanel({
  id,
  categories,
  exts,
  onChanged,
  onDeleted,
}: {
  id: number
  categories: string[]
  exts: string[]
  onChanged: () => void
  onDeleted: () => void
}) {
  const { push } = useToast()
  const { close } = usePanel()
  const [m, setM] = useState<MaterialDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [vid, setVid] = useState<number | null>(null)
  const [text, setText] = useState<TextInfo | null>(null)
  const [textLoading, setTextLoading] = useState(false)
  const [name, setName] = useState('')
  const [cat, setCat] = useState('')
  const [notes, setNotes] = useState('')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [scopeOpen, setScopeOpen] = useState(false)
  const [scopeType, setScopeType] = useState<Tab>('general')
  const [scopeRows, setScopeRows] = useState<ScopeRow[]>([{ ...EMPTY_SCOPE }])
  const [tree, setTree] = useState<SchoolNode[]>([])
  const [treeLoading, setTreeLoading] = useState(false)
  const [scopeSaving, setScopeSaving] = useState(false)
  const [vNote, setVNote] = useState('')
  const [uploading, setUploading] = useState(false)
  const [converting, setConverting] = useState(false)
  const [convStatus, setConvStatus] = useState<'idle' | 'checking' | 'ok' | 'unavailable'>('idle')
  const [convMethod, setConvMethod] = useState('')
  const [convPages, setConvPages] = useState<number | null>(null)
  const [convNonce, setConvNonce] = useState(0)
  const [polls, setPolls] = useState(0)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    try {
      const r = await api<{ material: MaterialDetail }>(`/api/materials/${id}`)
      setM(r.material)
      setError('')
    } catch (e: any) {
      setError(e?.message || '材料载入失败')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    load()
  }, [load])

  // 只在切换材料时同步可编辑字段，避免后台刷新覆盖正在输入的内容。
  useEffect(() => {
    if (!m) return
    setName(m.name)
    setCat(m.category || '其他')
    setNotes(m.notes || '')
    setDirty(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m?.id])

  const versions = m?.versions || []
  const cur = useMemo<MaterialVersion | null>(
    () => versions.find((v) => v.id === vid) || m?.current || versions[0] || null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [m, vid]
  )
  const curId = cur?.id || 0
  const convertedPath = cur?.converted_path || ''
  const pending = ((cur?.text_meta?.status || m?.text_status) || '') === 'pending'

  useEffect(() => {
    if (!m || !curId) return
    let cancelled = false
    setTextLoading(true)
    api<TextInfo>(`/api/materials/${m.id}/text`, { query: { version: curId } })
      .then((r) => {
        if (!cancelled) setText(r)
      })
      .catch(() => {
        if (!cancelled) setText(null)
      })
      .finally(() => {
        if (!cancelled) setTextLoading(false)
      })
    return () => {
      cancelled = true
    }
    // pending 变化说明后台解析刚结束，需要重新取一次文字。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m?.id, curId, pending])

  // 文字解析在后台线程进行：解析期间定时刷新，最多约 75 秒。
  useEffect(() => {
    setPolls(0)
  }, [curId])
  useEffect(() => {
    if (!pending || polls >= 30) return
    const t = setTimeout(() => {
      setPolls((p) => p + 1)
      load()
    }, 2500)
    return () => clearTimeout(t)
  }, [pending, polls, load])

  useEffect(() => {
    setConvMethod('')
    setConvPages(null)
  }, [curId])

  // 转换结果由后端的文件接口提供；这里探测它是否真的返回 PDF。
  useEffect(() => {
    if (!m || !curId || !convertedPath) {
      setConvStatus('idle')
      return
    }
    let cancelled = false
    setConvStatus('checking')
    // fetchBuffer 内部会补上本机令牌，这里传原始路径即可。
    fetchBuffer(`/api/materials/${m.id}/file?version=${curId}&converted=1`)
      .then((buf) => {
        if (cancelled) return
        const head = String.fromCharCode(...Array.from(new Uint8Array(buf.slice(0, 5))))
        setConvStatus(head === '%PDF-' ? 'ok' : 'unavailable')
      })
      .catch(() => {
        if (!cancelled) setConvStatus('unavailable')
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m?.id, curId, convertedPath, convNonce])

  const saveInfo = async () => {
    if (!m) return
    if (!name.trim()) {
      push('名称不能为空', 'err')
      return
    }
    setSaving(true)
    try {
      const r = await api<{ material: MaterialDetail }>(`/api/materials/${m.id}`, {
        method: 'PATCH',
        body: { name: name.trim(), category: cat, notes },
      })
      setM(r.material)
      setDirty(false)
      push('已保存', 'ok')
      onChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setSaving(false)
    }
  }

  const openScopeEditor = async () => {
    if (!m) return
    setScopeType(m.scope_type)
    setScopeRows(scopesToRows(m.scopes))
    setScopeOpen(true)
    if (!tree.length && !treeLoading) {
      setTreeLoading(true)
      try {
        const r = await api<{ schools: SchoolNode[] }>('/api/hierarchy/tree')
        setTree(r.schools || [])
      } catch (e: any) {
        push(e.message, 'err')
      } finally {
        setTreeLoading(false)
      }
    }
  }

  const saveScope = async () => {
    if (!m) return
    const scopes = scopeType === 'dedicated' ? cleanScopes(scopeRows) : []
    if (scopeType === 'dedicated' && !scopes.length) {
      push('专用材料必须绑定至少一所学校', 'err')
      return
    }
    setScopeSaving(true)
    try {
      const r = await api<{ material: MaterialDetail }>(`/api/materials/${m.id}`, { method: 'PATCH', body: { scope_type: scopeType, scopes } })
      setM(r.material)
      setScopeOpen(false)
      push('范围已更新', 'ok')
      onChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setScopeSaving(false)
    }
  }

  const uploadVersion = async (file: File) => {
    if (!m) return
    setUploading(true)
    try {
      const form = new FormData()
      form.append('file', file)
      form.append('note', vNote.trim())
      const r = await upload<{ material: MaterialDetail }>(`/api/materials/${m.id}/versions`, form)
      setM(r.material)
      setVid(null)
      setVNote('')
      push('新版本已上传，正在本机解析文字内容…', 'ok')
      onChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setUploading(false)
    }
  }

  const convert = async () => {
    if (!m || !cur) return
    setConverting(true)
    try {
      const src = cur.file_path
      const dst = src.replace(/[^/\\]+$/, 'converted.pdf')
      const shell = await convertDocx(src, dst)
      const path = `/api/materials/${m.id}/versions/${cur.id}/convert`
      const r = shell.ok
        ? await api<{ converted_path: string; method: string; page_count: number | null }>(path, { body: { pdf_path: dst } })
        : await api<{ converted_path: string; method: string; page_count: number | null }>(path, { body: { method: 'simple' } })
      setConvMethod(r.method || (shell.ok ? 'desktop' : 'simple'))
      setConvPages(r.page_count ?? null)
      setConvNonce((n) => n + 1)
      push(r.method === 'simple' ? '已用简化排版转换：保留文字与表格，不保留原排版' : '已转换为 PDF', 'ok')
      await load()
      onChanged()
    } catch (e: any) {
      push(e.message, 'err')
    } finally {
      setConverting(false)
    }
  }

  const remove = async () => {
    if (!m) return
    setDeleteOpen(false)
    try {
      await api(`/api/materials/${m.id}`, { method: 'DELETE' })
      push('材料已删除', 'ok')
      onDeleted()
      close()
    } catch (e: any) {
      push(e.message, 'err')
    }
  }

  if (loading) return <Loading text="正在载入材料…" />
  if (!m) {
    return (
      <Callout tone="err">
        <div className="grow">
          {error || '材料不存在'}
          <div>
            <button className="btn sm" onClick={load}>
              重试
            </button>
          </div>
        </div>
      </Callout>
    )
  }

  const catOptions = Array.from(new Set([...(categories.length ? categories : []), cat || m.category || '其他']))
  const ext = (cur?.ext || m.ext || '').toLowerCase()

  return (
    <div>
      <div className="section-title" style={{ marginTop: 0 }}>
        预览 · 第 {cur?.version_no ?? 1} 版
      </div>
      <Preview
        m={m}
        v={cur}
        text={text}
        textLoading={textLoading}
        pending={pending}
        convStatus={convStatus}
        convMethod={convMethod}
        convPages={convPages}
        converting={converting}
        onConvert={convert}
      />

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title">
          <FileText size={14} /> 基本信息
        </div>
        <div className="stack">
          <Field label="名称">
            <input
              className="input"
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                setDirty(true)
              }}
            />
          </Field>
          <Field label="类别">
            <select
              className="select"
              value={cat}
              onChange={(e) => {
                setCat(e.target.value)
                setDirty(true)
              }}
            >
              {catOptions.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </Field>
          <Field label="备注">
            <textarea
              className="textarea"
              style={{ minHeight: 60 }}
              value={notes}
              onChange={(e) => {
                setNotes(e.target.value)
                setDirty(true)
              }}
            />
          </Field>
          <div className="row">
            <span className="small dim grow">{dirty ? '有未保存的修改' : `文件：${cur?.original_name || m.file_name || '—'}（${fmtSize(cur?.size ?? m.size)}${ext ? ` · ${ext}` : ''}）`}</span>
            <button className="btn sm primary" onClick={saveInfo} disabled={!dirty || saving}>
              {saving ? '保存中…' : '保存'}
            </button>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-title">范围</div>
        <div className="row" style={{ marginBottom: 8 }}>
          <Tag tone={m.scope_type === 'dedicated' ? 'accent' : undefined}>{m.scope_type === 'dedicated' ? '专用' : '通用'}</Tag>
          <span className="small muted grow truncate" title={m.scope_label}>
            {m.scope_label}
          </span>
          <button className="btn sm" onClick={() => (scopeOpen ? setScopeOpen(false) : openScopeEditor())}>
            {scopeOpen ? '收起' : '修改范围'}
          </button>
        </div>
        <Callout tone="plain">{SCOPE_NOTE}</Callout>
        {scopeOpen && (
          <div className="stack" style={{ marginTop: 12 }}>
            <Segmented options={SCOPE_OPTIONS} value={scopeType} onChange={setScopeType} />
            {scopeType === 'dedicated' ? (
              <ScopeEditor tree={tree} rows={scopeRows} onChange={setScopeRows} loading={treeLoading} />
            ) : (
              <div className="small dim">通用材料可以用于任何申请。</div>
            )}
            <div className="row">
              <span className="grow" />
              <button className="btn sm" onClick={() => setScopeOpen(false)} disabled={scopeSaving}>
                取消
              </button>
              <button className="btn sm primary" onClick={saveScope} disabled={scopeSaving}>
                {scopeSaving ? '保存中…' : '保存范围'}
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="section-title">文字内容</div>
      {textLoading ? (
        <Loading text="正在读取文字…" />
      ) : text ? (
        <>
          <div className="small muted" style={{ marginBottom: 6 }}>
            共 {text.text_len} 字{text.ocr_used ? ' · 含 OCR 识别' : ''}
            {text.truncated ? ' · 仅显示前 6000 字' : ''}
          </div>
          {text.text ? <div className="raw-text">{text.text}</div> : <div className="small dim">{pending ? '正在本机解析文字内容…' : '没有解析出文字内容。'}</div>}
        </>
      ) : (
        <div className="small dim">无法读取文字内容。</div>
      )}

      <div className="section-title">版本</div>
      <div className="stack" style={{ gap: 7 }}>
        {versions.map((v) => (
          <div className="item-row" key={v.id}>
            <div className="grow">
              <div className="small">
                <b>第 {v.version_no} 版</b>{' '}
                {v.id === m.current_version_id && <Tag tone="ok">当前版本</Tag>}{' '}
                {v.id === cur?.id && v.id !== m.current_version_id && <Tag>预览中</Tag>}
              </div>
              <div className="small dim truncate" title={v.original_name}>
                {v.original_name} · {fmtSize(v.size)}
                {v.page_count ? ` · ${v.page_count} 页` : ''}
              </div>
              <div className="small dim">
                {fmtDateTime(v.created_at)}
                {v.note ? ` · ${v.note}` : ''}
              </div>
            </div>
            <button className="btn sm" onClick={() => setVid(v.id)} disabled={v.id === cur?.id}>
              预览
            </button>
          </div>
        ))}
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <input className="input sm grow" placeholder="版本说明（可选）" value={vNote} onChange={(e) => setVNote(e.target.value)} disabled={uploading} />
        <button className="btn sm" onClick={() => fileRef.current?.click()} disabled={uploading}>
          <Upload size={13} /> {uploading ? '上传中…' : '上传新版本'}
        </button>
      </div>
      <input
        ref={fileRef}
        type="file"
        accept={exts.length ? exts.join(',') : undefined}
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) uploadVersion(f)
        }}
      />

      <div className="section-title">使用情况</div>
      <div className="row">
        <span className="small muted grow">被 {m.used_by} 个申请使用</span>
        <button className="btn sm danger" onClick={() => setDeleteOpen(true)}>
          <Trash2 size={13} /> 删除
        </button>
      </div>
      <div className="small dim" style={{ marginTop: 6 }}>
        删除后，引用它的申请会提示材料缺失。
      </div>

      <Confirm
        open={deleteOpen}
        title="删除材料"
        danger
        confirmText="删除"
        message={`确定删除「${m.name}」吗？删除后，引用它的申请会提示材料缺失。`}
        onConfirm={remove}
        onCancel={() => setDeleteOpen(false)}
      />
    </div>
  )
}

// ---------------------------------------------------------------- 页面

export default function Materials() {
  const { open: openPanel, close: closePanel, panel } = usePanel()
  const { refreshHome } = useApp()
  const { push } = useToast()

  const [tab, setTab] = useState<Tab>('general')
  const [qInput, setQInput] = useState('')
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('')
  const [items, setItems] = useState<Material[]>([])
  const paged = usePages(items, tab + q)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<number | null>(null)
  const [categories, setCategories] = useState<string[]>([])
  const [exts, setExts] = useState<string[]>([])
  const [tree, setTree] = useState<SchoolNode[]>([])
  const [treeLoading, setTreeLoading] = useState(true)
  const [importFiles, setImportFiles] = useState<File[] | null>(null)
  const [over, setOver] = useState(false)
  const [tick, setTick] = useState(0)
  const [pollCount, setPollCount] = useState(0)
  const fileRef = useRef<HTMLInputElement>(null)
  const shownKey = useRef('')

  const reload = useCallback(() => setTick((t) => t + 1), [])
  const notify = useCallback(() => {
    reload()
    refreshHome()
  }, [reload, refreshHome])

  // 关键词输入做 300 毫秒防抖。
  useEffect(() => {
    const t = setTimeout(() => setQ(qInput), 300)
    return () => clearTimeout(t)
  }, [qInput])

  useEffect(() => {
    let cancelled = false
    api<{ categories: string[]; supported_exts: string[] }>('/api/materials/categories')
      .then((r) => {
        if (cancelled) return
        setCategories(r.categories || [])
        setExts(r.supported_exts || [])
      })
      .catch(() => {
        /* 类别载入失败不阻塞列表 */
      })
    api<{ schools: SchoolNode[] }>('/api/hierarchy/tree')
      .then((r) => {
        if (!cancelled) setTree(r.schools || [])
      })
      .catch(() => {
        /* 没有学校时仍可导入通用材料 */
      })
      .finally(() => {
        if (!cancelled) setTreeLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const query = useMemo(() => ({ tab, q: q || undefined, category: category || undefined }), [tab, q, category])

  useEffect(() => {
    let cancelled = false
    const key = JSON.stringify(query)
    // 只有筛选条件变化时才显示加载态；后台刷新（解析中、保存后）不打断列表。
    if (shownKey.current !== key) setLoading(true)
    api<{ items: Material[]; total: number }>('/api/materials', { query })
      .then((r) => {
        if (cancelled) return
        setItems(r.items || [])
        setError('')
        shownKey.current = key
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || '材料载入失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [query, tick])

  // 有材料还在解析文字时定时刷新列表，让“解析中…”自动消失。
  const hasPending = items.some((m) => m.text_status === 'pending')
  useEffect(() => {
    setPollCount(0)
  }, [query])
  useEffect(() => {
    if (!hasPending || pollCount >= 30) return
    const t = setTimeout(() => {
      setPollCount((c) => c + 1)
      reload()
    }, 3000)
    return () => clearTimeout(t)
  }, [hasPending, pollCount, query, reload])

  const openMaterial = useCallback(
    (id: number) => {
      setSelected(id)
      openPanel('材料详情', <MaterialPanel id={id} categories={categories} exts={exts} onChanged={notify} onDeleted={notify} />, `material-${id}`)
    },
    [openPanel, categories, exts, notify]
  )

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

  const addFiles = useCallback(
    (list: File[]) => {
      const ok: File[] = []
      const bad: string[] = []
      for (const f of list) {
        if (exts.length && !exts.includes(extOf(f.name))) bad.push(f.name)
        else ok.push(f)
      }
      if (bad.length) {
        push(`不支持的文件类型：${bad.slice(0, 3).join('、')}${bad.length > 3 ? ' 等' : ''}。支持 PDF、DOCX、TXT、CSV、XLSX 和常见图片。`, 'err')
      }
      if (!ok.length) return
      setImportFiles((prev) => {
        const seen = new Set((prev || []).map((f) => `${f.name}/${f.size}/${f.lastModified}`))
        return [...(prev || []), ...ok.filter((f) => !seen.has(`${f.name}/${f.size}/${f.lastModified}`))]
      })
    },
    [exts, push]
  )

  const onPick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const list = Array.from(e.target.files || [])
    e.target.value = ''
    if (list.length) addFiles(list)
  }

  const active = !!(q || category)
  const clearFilters = () => {
    setQInput('')
    setQ('')
    setCategory('')
  }

  const groups = useMemo(() => {
    if (tab !== 'dedicated') return []
    const map = new Map<string, Material[]>()
    for (const m of items) {
      const names = Array.from(new Set(((m.scopes || []) as MaterialScope[]).map((s) => s.school_name).filter(Boolean)))
      if (!names.length) names.push('未绑定学校')
      for (const n of names) {
        const list = map.get(n) || []
        list.push(m)
        map.set(n, list)
      }
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0], 'zh-Hans-CN'))
  }, [items, tab])

  const renderRow = (m: Material) => <MaterialRow key={m.id} m={m} selected={selected === m.id} onOpen={openMaterial} />

  return (
    <div className="main-inner">
      <div className="page-head">
        <div className="grow">
          <h1>材料库</h1>
          <div className="page-desc">通用材料可以用于任何申请；专用材料绑定到学校，只在该校的申请里出现。解析与 OCR 都在本机完成。</div>
        </div>
        <div className="page-actions">
          <AskAiButton
            question={selected ? '请读取当前材料，概括主要内容并检查表达、事实一致性和可改进之处。不要虚构经历。' : '请盘点我的材料库，结合进行中的申请检查材料缺口，并给出准备顺序。'}
            context={{ page: 'materials', ...(selected ? { material_id: selected } : {}) }}
            label={selected ? '分析当前材料' : '问 AI'}
          />
          <button className="btn primary" onClick={() => fileRef.current?.click()}>
            <Upload size={14} /> 导入材料
          </button>
        </div>
      </div>

      <Tabs
        tabs={[
          { key: 'general' as Tab, label: '通用材料' },
          { key: 'dedicated' as Tab, label: '专用材料' },
        ]}
        value={tab}
        onChange={setTab}
      />

      <div
        className={cx('dropzone', over && 'over')}
        role="button"
        tabIndex={0}
        onClick={() => fileRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            fileRef.current?.click()
          }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const list = Array.from(e.dataTransfer.files || [])
          if (list.length) addFiles(list)
        }}
      >
        <Upload size={20} />
        <div style={{ fontWeight: 700, marginTop: 6 }}>把文件拖到这里，或点击选择</div>
        <div className="small dim">支持 PDF、DOCX、TXT、CSV、XLSX 和常见图片，可以一次选多份。</div>
      </div>
      <input ref={fileRef} type="file" multiple accept={exts.length ? exts.join(',') : undefined} hidden onChange={onPick} />

      <div className="filter-bar" style={{ marginTop: 14 }}>
        <div className="row" style={{ flex: '1 1 220px', minWidth: 200, gap: 6 }}>
          <Search size={15} className="dim" style={{ flex: '0 0 auto' }} />
          <input className="input grow" type="search" placeholder="搜索名称、文件名、备注或正文" value={qInput} onChange={(e) => setQInput(e.target.value)} aria-label="关键词" />
        </div>
        <select className="select" value={category} aria-label="类别" onChange={(e) => setCategory(e.target.value)}>
          <option value="">全部类别</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        {active && (
          <button className="btn sm ghost" onClick={clearFilters}>
            <X size={13} /> 清空筛选
          </button>
        )}
        <span className="grow" />
        <span className="small muted">{loading ? '正在查询…' : `共 ${items.length} 份`}</span>
      </div>

      {error && (
        <div style={{ marginBottom: 12 }}>
          <Callout tone="err" action={<button className="btn sm" onClick={reload}>重试</button>}>
            {error}
          </Callout>
        </div>
      )}

      {loading && items.length === 0 ? (
        <Loading text="正在载入材料…" />
      ) : items.length === 0 ? (
        active ? (
          <Empty
            title="没有符合条件的材料"
            desc="换个关键词或类别试试，也可以清空筛选后重新查看。"
            action={
              <button className="btn" onClick={clearFilters}>
                清空筛选
              </button>
            }
          />
        ) : tab === 'general' ? (
          <Empty
            title="材料库还是空的"
            desc="建议先导入成绩单、排名证明、个人陈述——几乎所有申请都会用到。"
            action={
              <button className="btn primary" onClick={() => fileRef.current?.click()}>
                <Upload size={14} /> 导入材料
              </button>
            }
          />
        ) : (
          <Empty
            title="还没有专用材料"
            desc="专用材料绑定到具体学校，只会在该校的申请里出现，例如某校指定格式的申请表。"
            action={
              <button className="btn primary" onClick={() => fileRef.current?.click()}>
                <Upload size={14} /> 导入材料
              </button>
            }
          />
        )
      ) : tab === 'dedicated' ? (
        <div>
          {groups.map(([school, list]) => (
            <div key={school} style={{ marginBottom: 18 }}>
              <div className="section-title">
                {school} · {list.length} 份
              </div>
              <div className="stack">{list.map(renderRow)}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="stack">{paged.controls}{paged.rows.map(renderRow)}</div>
      )}

      {importFiles && importFiles.length > 0 && (
        <ImportModal
          files={importFiles}
          defaultScope={tab}
          tree={tree}
          treeLoading={treeLoading}
          categories={categories.length ? categories : ['其他']}
          onClose={() => setImportFiles(null)}
          onDone={() => notify()}
        />
      )}
    </div>
  )
}

import React, { useEffect, useMemo, useState } from 'react'
import { Check, FileSearch, Pencil, Save, X } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import type { Material, ProfileField } from '../lib/types'
import { cx, fmtSize } from '../lib/format'
import { Callout, Empty, Field, Loading, Modal, useToast } from '../components/ui'
import { Term } from '../components/Term'
import { AskAiButton } from '../components/AskAiButton'

const SECTIONS: { title: string; desc?: string; keys: string[] }[] = [
  { title: '基本信息', keys: ['name', 'undergrad_school', 'undergrad_college', 'major', 'grade', 'grad_year', 'qualification'] },
  { title: '成绩与英语', desc: '这些数据用于比对招生条件。空着的项在 AI 定位里会显示为“缺少证据”。', keys: ['rank', 'rank_total', 'gpa', 'cet4', 'cet6', 'ielts', 'toefl'] },
  { title: '科研与竞赛', keys: ['research', 'competitions'] },
  { title: '意向', keys: ['interests', 'region_pref', 'advisor'] },
  { title: '联系方式', desc: '只保存在本机，用于提醒邮件和导出文件。', keys: ['email', 'phone', 'notes'] },
]
const LONG_KEYS = ['research', 'competitions', 'interests', 'notes']
const REGIONS = ['北京', '上海', '江苏', '浙江', '广东', '湖北', '陕西', '四川', '天津', '山东', '福建', '湖南', '安徽', '辽宁', '黑龙江', '吉林', '重庆', '河南', '河北', '江西', '广西', '云南', '甘肃']
const QUAL = ['已确定具备', '预计具备', '尚不确定', '无']

type ExtractItem = { key: string; label: string; value: string; excerpt: string; location: string; version_id: number; material_id: number; material_name: string; confidence: number }

export default function Profile() {
  const { refreshProfile, refreshHome, profileMap } = useApp()
  const toast = useToast()
  const [fields, setFields] = useState<ProfileField[]>([])
  const [values, setValues] = useState<Record<string, string>>({})
  const [dirty, setDirty] = useState<Record<string, boolean>>({})
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [extractOpen, setExtractOpen] = useState(false)
  const [materials, setMaterials] = useState<Material[]>([])
  const [picked, setPicked] = useState<number[]>([])
  const [extracting, setExtracting] = useState(false)
  const [results, setResults] = useState<ExtractItem[]>([])
  const [selected, setSelected] = useState<Record<string, boolean>>({})

  const load = async () => {
    const r = await api('/api/profile')
    setFields(r.fields)
    const v: Record<string, string> = {}
    for (const f of r.fields as ProfileField[]) v[f.key] = f.value
    setValues(v)
    setDirty({})
    setLoading(false)
  }
  useEffect(() => {
    load()
  }, [])

  const byKey = useMemo(() => Object.fromEntries(fields.map((f) => [f.key, f])), [fields])
  const set = (k: string, v: string) => {
    setValues((s) => ({ ...s, [k]: v }))
    setDirty((d) => ({ ...d, [k]: true }))
  }
  const pct = useMemo(() => {
    const r = parseFloat(values.rank || ''), t = parseFloat(values.rank_total || '')
    return r > 0 && t > 0 ? `${((r / t) * 100).toFixed(1)}%` : ''
  }, [values.rank, values.rank_total])

  const save = async () => {
    setSaving(true)
    try {
      const payload: Record<string, string> = {}
      for (const k of Object.keys(dirty)) payload[k] = values[k] ?? ''
      if (!Object.keys(payload).length) {
        toast.push('没有需要保存的修改')
        return
      }
      await api('/api/profile', { method: 'PUT', body: { fields: payload } })
      await load()
      await refreshProfile()
      refreshHome()
      setEditing(false)
      toast.push('档案已保存', 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setSaving(false)
    }
  }

  const openExtract = async () => {
    setExtractOpen(true)
    setResults([])
    try {
      const r = await api('/api/materials?tab=all')
      setMaterials(r.items)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const runExtract = async () => {
    if (!picked.length) return
    setExtracting(true)
    try {
      const r = await api('/api/profile/extract', { body: { material_ids: picked } })
      setResults(r.items)
      const sel: Record<string, boolean> = {}
      for (const it of r.items as ExtractItem[]) sel[it.key] = !values[it.key] || values[it.key] !== it.value
      setSelected(sel)
    } catch (e: any) {
      toast.push(e.message, 'err')
    } finally {
      setExtracting(false)
    }
  }
  const applyExtract = async () => {
    const items = results.filter((r) => selected[r.key])
    if (!items.length) return
    try {
      const r = await api('/api/profile/apply-extract', { body: { items } })
      await load()
      await refreshProfile()
      setExtractOpen(false)
      toast.push(`已填入 ${r.applied} 个字段，可核对后修改`, 'ok')
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  if (loading) return <Loading large />

  const renderInput = (key: string) => {
    const label = byKey[key]?.label || (key==='undergrad_college'?'本科院系':key)
    const v = values[key] ?? ''
    if (key === 'qualification') {
      return (
        <Field label={<>是否具备<Term>推免资格</Term></>}>
          <select className="select" value={v} onChange={(e) => set(key, e.target.value)}>
            <option value="">未填写</option>
            {QUAL.map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
        </Field>
      )
    }
    if (key === 'region_pref') {
      const cur = v.split(/[、,，\s/]+/).filter(Boolean)
      const toggle = (r: string) => set(key, (cur.includes(r) ? cur.filter((x) => x !== r) : [...cur, r]).join('、'))
      return (
        <Field label={label} full hint="用于通知筛选和 AI 定位。">
          <div className="row wrap" style={{ gap: 6 }}>
            {REGIONS.map((r) => (
              <button key={r} type="button" className={cx('btn sm', cur.includes(r) && 'soft')} onClick={() => toggle(r)}>
                {r}
              </button>
            ))}
          </div>
        </Field>
      )
    }
    if (key === 'rank') {
      return (
        <Field label="成绩排名（名次 / 分母）" hint={pct ? `当前排名前 ${pct}` : '如 5 / 120'}>
          <div className="row">
            <input className="input" value={v} onChange={(e) => set(key, e.target.value)} placeholder="5" inputMode="numeric" />
            <span className="dim">/</span>
            <input className="input" value={values.rank_total ?? ''} onChange={(e) => set('rank_total', e.target.value)} placeholder="120" inputMode="numeric" />
          </div>
        </Field>
      )
    }
    if (key === 'rank_total') return null
    if (LONG_KEYS.includes(key)) {
      return (
        <Field label={label} full>
          <textarea className="textarea" value={v} onChange={(e) => set(key, e.target.value)} />
        </Field>
      )
    }
    return (
      <Field label={label}>
        <input className="input" value={v} onChange={(e) => set(key, e.target.value)} />
      </Field>
    )
  }

  const provenance = (key: string) => {
    const f = byKey[key]
    if (!f || dirty[key]) return dirty[key] ? <div className="small dim">已修改，保存后记为手动填写</div> : null
    if (f.source === 'extracted' && f.source_excerpt) {
      return (
        <div className="small" style={{ color: 'var(--info)', marginTop: 2 }} title={f.source_excerpt}>
          来自材料{f.source_location ? ` ${f.source_location}` : ''}：{f.source_excerpt.slice(0, 46)}{f.source_excerpt.length > 46 ? '…' : ''}
        </div>
      )
    }
    return null
  }

  return (
    <div className="main-inner profile-page">
      <div className="page-head">
        <div className="grow">
          <h1>个人档案 <span className="tag info">已填 {fields.filter(f => values[f.key]?.trim()).length} / {fields.length} 项</span></h1>
          <div className="page-desc">档案用于预填申请字段、比对招生条件和 AI 定位。</div>
        </div>
        <div className="page-actions">
          <AskAiButton question="请检查我的个人档案，指出影响通知筛选、条件比对和院校定位的缺失信息，并给出补充建议。" context={{ page: 'profile' }} />
          {editing ? (
            <>
              <button className="btn" disabled={saving} onClick={() => {
                // 取消只丢弃本次草稿，恢复上一次保存的档案。
                setValues(Object.fromEntries(fields.map(f => [f.key, f.value])))
                setDirty({})
                setEditing(false)
              }}>取消</button>
              <button className="btn primary" onClick={save} disabled={saving || !Object.keys(dirty).length}>
                <Save size={14} /> {saving ? '保存中…' : '保存修改'}
              </button>
            </>
          ) : (
            <>
              <button className="btn" onClick={openExtract}><FileSearch size={14} /> 从材料提取</button>
              <button className="btn primary" onClick={() => setEditing(true)}><Pencil size={14} /> 编辑档案</button>
            </>
          )}
        </div>
      </div>

      {!profileMap.rank && (
        <div style={{ marginBottom: 14 }}>
          <Callout tone="info">还没有填写成绩排名。多数学校会卡排名或英语成绩，建议尽早补全。</Callout>
        </div>
      )}

      <div className="dossier">
        {SECTIONS.map((section, index) => (
          <section key={section.title}>
            <h2><span aria-hidden="true">0{index + 1}</span>{section.title}</h2>
            {editing ? (
              <div>
                {section.desc && <p className="small muted">{section.desc}</p>}
                <fieldset className="form-grid" disabled={saving}>
                  {section.keys.filter(k => k !== 'rank_total').map(k => (
                    <div key={k} className={LONG_KEYS.includes(k) || k === 'region_pref' ? 'full' : ''}>
                      {renderInput(k)}
                      {provenance(k)}
                    </div>
                  ))}
                </fieldset>
              </div>
            ) : (
              <dl>
                {section.keys.map(k => (
                  <div key={k} className={LONG_KEYS.includes(k) || k === 'region_pref' ? 'full' : ''}>
                    <dt>{byKey[k]?.label || (k==='undergrad_college'?'本科院系':k)}</dt>
                    <dd>{values[k]?.trim() ? values[k] : <span className="dim">—</span>}
                      {k === 'rank' && pct && <span className="tag info">前 {pct}</span>}
                      {provenance(k)}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </section>
        ))}
      </div>

      <Modal
        open={extractOpen}
        title="从材料提取档案信息"
        wide
        onClose={() => setExtractOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setExtractOpen(false)}>关闭</button>
            {results.length ? (
              <button className="btn primary" onClick={applyExtract}>填入所选字段</button>
            ) : (
              <button className="btn primary" onClick={runExtract} disabled={!picked.length || extracting}>
                {extracting ? '正在解析…' : '开始提取'}
              </button>
            )}
          </>
        }
      >
        <p className="muted small">解析和 OCR 都在本机完成。提取结果会附带出处，填入后仍可手动纠错。</p>
        {!results.length ? (
          materials.length === 0 ? (
            <Empty title="材料库还是空的" desc="先到“材料库”导入成绩单、个人陈述或获奖证书。" />
          ) : (
            <div className="stack" style={{ maxHeight: 360, overflowY: 'auto' }}>
              {materials.map((m) => (
                <label key={m.id} className={cx('list-item', picked.includes(m.id) && 'selected')} style={{ alignItems: 'center' }}>
                  <input type="checkbox" checked={picked.includes(m.id)} onChange={() => setPicked((p) => (p.includes(m.id) ? p.filter((x) => x !== m.id) : [...p, m.id]))} style={{ accentColor: 'var(--accent)' }} />
                  <div className="grow">
                    <div className="list-title">{m.name}</div>
                    <div className="list-meta">
                      <span className="tag">{m.category}</span>
                      <span>{m.file_name}</span>
                      <span>{fmtSize(m.size)}</span>
                      <span className={cx('tag', m.scope_type === 'dedicated' ? 'accent' : '')}>{m.scope_label}</span>
                      {m.ocr_used && <span className="tag info">OCR</span>}
                    </div>
                  </div>
                </label>
              ))}
            </div>
          )
        ) : (
          <div className="stack">
            {results.map((r) => (
              <label key={r.key} className={cx('list-item', selected[r.key] && 'selected')} style={{ alignItems: 'flex-start' }}>
                <input type="checkbox" checked={!!selected[r.key]} onChange={() => setSelected((s) => ({ ...s, [r.key]: !s[r.key] }))} style={{ marginTop: 4, accentColor: 'var(--accent)' }} />
                <div className="grow">
                  <div className="row">
                    <span className="tag">{r.label}</span>
                    <b>{r.value}</b>
                    {values[r.key] && values[r.key] !== r.value && <span className="small warn" style={{ color: 'var(--warn)' }}>当前值：{values[r.key]}</span>}
                  </div>
                  <div className="small muted" style={{ marginTop: 4 }}>
                    出处：{r.material_name || `材料 #${r.material_id}`} {r.location || ''}
                  </div>
                  <div className="small dim pre-wrap" style={{ marginTop: 2 }}>“{r.excerpt}”</div>
                </div>
              </label>
            ))}
          </div>
        )}
      </Modal>
      <span style={{ display: 'none' }}>
        <Check size={1} />
        <X size={1} />
      </span>
    </div>
  )
}

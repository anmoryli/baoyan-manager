import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Check, Sparkles } from 'lucide-react'
import { api } from '../lib/api'
import { useApp } from '../state'
import { Field, useToast } from '../components/ui'
import { Term } from '../components/Term'

const REGIONS = ['北京', '上海', '江苏', '浙江', '广东', '湖北', '陕西', '四川', '天津', '山东', '福建', '湖南', '安徽', '辽宁', '黑龙江', '吉林', '重庆', '河南', '河北', '江西', '广西', '云南', '甘肃', '其他']

const STAGES = [
  ['本校推免资格准备', '先确认有没有推免资格、排名够不够用'],
  ['夏令营', '5–7 月报名，暑期考核'],
  ['预推免', '8–9 月，正式填报前最后一批机会'],
  ['正式填报', '9 月下旬在研招网推免服务系统填志愿'],
  ['复试', '按学院通知参加考核'],
  ['待录取确认', '收到通知后在规定时间内确认'],
  ['归档', '记录去向、备份材料'],
]

export default function Onboarding() {
  const { refreshAll } = useApp()
  const toast = useToast()
  const nav = useNavigate()
  const [step, setStep] = useState(0)
  const [saving, setSaving] = useState(false)
  const [f, setF] = useState<Record<string, string>>({
    name: '', undergrad_school: '', major: '', grade: '', grad_year: '', qualification: '预计具备',
    rank: '', rank_total: '', gpa: '', cet4: '', cet6: '', interests: '', research: '', competitions: '',
  })
  const [regions, setRegions] = useState<string[]>([])
  const set = (k: string, v: string) => setF((s) => ({ ...s, [k]: v }))
  const toggleRegion = (r: string) => setRegions((s) => (s.includes(r) ? s.filter((x) => x !== r) : [...s, r]))

  const finish = async (skip = false) => {
    setSaving(true)
    try {
      const fields = skip ? {} : { ...f, region_pref: regions.join('、') }
      await api('/api/onboarding/complete', { body: { fields } })
      await refreshAll()
      toast.push(skip ? '已跳过，可以随时在“个人档案”里补充' : '档案已建立，任务清单已生成', 'ok')
      nav('/')
    } catch (e: any) {
      toast.push(e.message || '保存失败', 'err')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="main-inner" style={{ maxWidth: 760 }}>
      <div style={{ marginBottom: 26 }}>
        <div className="tag accent" style={{ marginBottom: 10 }}>
          <Sparkles size={12} /> 第一次使用
        </div>
        <h1>欢迎使用保研全流程管理</h1>
        <p className="page-desc">
          先花两分钟建立个人档案。之后系统会按你的情况推荐院校、预填申请字段，并生成一份可以调整的任务清单。所有数据都保存在这台电脑上。
        </p>
      </div>

      <div className="row" style={{ marginBottom: 20, gap: 8 }}>
        {['基本信息', '成绩与意向', '任务清单'].map((t, i) => (
          <div key={t} className="row" style={{ gap: 8, opacity: i <= step ? 1 : 0.45 }}>
            <span
              style={{
                width: 22, height: 22, borderRadius: '50%', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 12,
                background: i < step ? 'var(--ok)' : i === step ? 'var(--accent)' : 'var(--surface-2)', color: i <= step ? '#fff' : 'var(--text-3)',
              }}
            >
              {i < step ? <Check size={13} /> : i + 1}
            </span>
            <span className={i === step ? '' : 'muted'} style={{ fontWeight: i === step ? 700 : 400 }}>
              {t}
            </span>
            {i < 2 && <span className="dim" style={{ margin: '0 6px' }}>›</span>}
          </div>
        ))}
      </div>

      {step === 0 && (
        <div className="card">
          <div className="card-title">基本信息</div>
          <div className="form-grid">
            <Field label="姓名">
              <input className="input" value={f.name} onChange={(e) => set('name', e.target.value)} placeholder="用于封面、导出文件命名和提醒邮件" />
            </Field>
            <Field label="本科院校">
              <input className="input" value={f.undergrad_school} onChange={(e) => set('undergrad_school', e.target.value)} placeholder="如：示例大学" />
            </Field>
            <Field label="本科专业">
              <input className="input" value={f.major} onChange={(e) => set('major', e.target.value)} placeholder="如：计算机科学与技术" />
            </Field>
            <Field label="年级 / 毕业届别">
              <div className="row">
                <input className="input" value={f.grade} onChange={(e) => set('grade', e.target.value)} placeholder="2023 级" />
                <input className="input" value={f.grad_year} onChange={(e) => set('grad_year', e.target.value)} placeholder="2027 届" />
              </div>
            </Field>
            <Field label={<>是否具备<Term>推免资格</Term></>} full hint="还不确定也没关系，之后可以在个人档案里修改。">
              <div className="row wrap">
                {['已确定具备', '预计具备', '尚不确定', '无'].map((o) => (
                  <button key={o} type="button" className={`btn sm ${f.qualification === o ? 'soft' : ''}`} onClick={() => set('qualification', o)}>
                    {o}
                  </button>
                ))}
              </div>
            </Field>
          </div>
        </div>
      )}

      {step === 1 && (
        <div className="card">
          <div className="card-title">成绩与意向</div>
          <div className="form-grid">
            <Field label="成绩排名（名次 / 分母）" hint="如 5 / 120；只填名次也可以。">
              <div className="row">
                <input className="input" value={f.rank} onChange={(e) => set('rank', e.target.value)} placeholder="5" inputMode="numeric" />
                <span className="dim">/</span>
                <input className="input" value={f.rank_total} onChange={(e) => set('rank_total', e.target.value)} placeholder="120" inputMode="numeric" />
              </div>
            </Field>
            <Field label="绩点 / GPA">
              <input className="input" value={f.gpa} onChange={(e) => set('gpa', e.target.value)} placeholder="3.8" />
            </Field>
            <Field label="英语四级">
              <input className="input" value={f.cet4} onChange={(e) => set('cet4', e.target.value)} placeholder="610" />
            </Field>
            <Field label="英语六级">
              <input className="input" value={f.cet6} onChange={(e) => set('cet6', e.target.value)} placeholder="560" />
            </Field>
            <Field label="兴趣方向" full hint="用于 AI 定位和通知筛选。">
              <input className="input" value={f.interests} onChange={(e) => set('interests', e.target.value)} placeholder="如：人工智能、系统方向" />
            </Field>
            <Field label="地域偏好（可多选）" full>
              <div className="row wrap" style={{ gap: 6 }}>
                {REGIONS.map((r) => (
                  <button key={r} type="button" className={`btn sm ${regions.includes(r) ? 'soft' : ''}`} onClick={() => toggleRegion(r)}>
                    {r}
                  </button>
                ))}
              </div>
            </Field>
            <Field label="科研经历（可稍后补充）" full>
              <textarea className="textarea" value={f.research} onChange={(e) => set('research', e.target.value)} placeholder="课题、角色、成果" />
            </Field>
            <Field label="竞赛获奖（可稍后补充）" full>
              <textarea className="textarea" value={f.competitions} onChange={(e) => set('competitions', e.target.value)} placeholder="如：ACM 区域赛银奖" />
            </Field>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="card">
          <div className="card-title">你的保研任务清单</div>
          <p className="muted small" style={{ marginBottom: 12 }}>
            下面七个阶段会生成一份默认任务清单。你可以随时增删任务、跳过已经不需要的阶段，也可以多校并行——每份申请都是独立的。
          </p>
          <div className="stack">
            {STAGES.map(([name, desc], i) => (
              <div key={name} className="row" style={{ alignItems: 'flex-start', padding: '8px 0', borderBottom: '1px solid var(--divider)' }}>
                <span className="tag outline" style={{ marginTop: 2 }}>{i + 1}</span>
                <div className="grow">
                  <b>{name}</b>
                  <div className="small muted">{desc}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="row" style={{ marginTop: 20 }}>
        <button className="btn ghost" onClick={() => finish(true)} disabled={saving}>
          跳过，稍后填写
        </button>
        <span className="grow" />
        {step > 0 && (
          <button className="btn" onClick={() => setStep((s) => s - 1)} disabled={saving}>
            上一步
          </button>
        )}
        {step < 2 ? (
          <button className="btn primary" onClick={() => setStep((s) => s + 1)}>
            下一步 <ArrowRight size={14} />
          </button>
        ) : (
          <button className="btn primary lg" onClick={() => finish(false)} disabled={saving}>
            {saving ? '正在保存…' : '完成，开始使用'}
          </button>
        )}
      </div>
    </div>
  )
}

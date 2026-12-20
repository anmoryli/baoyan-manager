import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowUpRight, BookOpenCheck, CalendarDays, Check, Plus, Sparkles } from 'lucide-react'
import { useApp } from '../state'
import { Modal, useToast } from '../components/ui'
import GrowthImport from '../components/GrowthImport'
import { batchGrowth, deleteGrowth, GrowthRecord, listGrowth, saveGrowth } from '../lib/growth'
import { agenda, currentTerm, sourceLink, today } from '../lib/planning'
import { api, fileUrl } from '../lib/api'
import type { EventItem } from '../lib/types'
import GrowthCoach from '../components/GrowthCoach'
import '../styles/planning.css'

const tabs = {plan:'学期计划',policy:'本校政策',calendar:'全部截止',review:'学期复盘',coach:'AI 成长助手'}
const termFields = {title:'学期',budget:'每周可用小时',graduate:'预计毕业日期',review:'复盘日期',summary:'本学期总结'}
const policyFields = {title:'政策名称',school:'学校',college:'学院',major:'专业',year:'适用届别',issuer:'发布单位',start:'生效日期',end:'截止日期',url:'原文链接',source:'文件及页码',topic:'条款主题',clause:'条款原文',basis:'采用或搁置的依据'}
const goalFields = {title:'目标或任务',term:'所属学期',area:'所属模块',person:'负责人',current:'当前值',target:'目标值',hours:'每周预计小时',due:'截止日期',time:'开始时间',until:'结束时间',note:'完成标准及待补证明'}
type Form = Record<string,any>
type Edit = {kind:string,row?:GrowthRecord,form:Form}
const modules = ['课程','竞赛','科研','社会实践','综合素质','申请','其他']

export function Deadlines({rows,limit}:{rows:GrowthRecord[],limit?:number}) {
  const list=agenda(rows)
  if(!list.length) return <p className="muted">暂无待办日期，给学期目标或项目添加截止时间后会显示在这里。</p>
  return <div className="pl-lines">{list.slice(0,limit).map(({row,due,title},i)=>{
    const days=Math.round((Date.parse(due.slice(0,10))-Date.parse(today()))/86400000)
    const clash=list.some(other=>other.row!==row && other.due===due && row.data.time && other.row.data.time &&
      row.data.time<(other.row.data.until||'23:59') && other.row.data.time<(row.data.until||'23:59'))
    return <Link key={i} to={sourceLink(row)}>
      <time className={days<=0?'pl-late':''}>{days<0?'逾期 '+(-days)+' 天':days===0?'今天':due.slice(0,10)}</time>
      <span>{title} {row.data.time} {clash && <b className="pl-late">时段重叠</b>}</span>
      <small>{row.data.person} {row.data.hours && row.data.hours+' 小时/周'}</small><ArrowUpRight size={15}/>
    </Link>
  })}</div>
}

export default function Growth() {
  const [params,setParams]=useSearchParams()
  const tab=params.get('tab')||'plan'
  const [rows,setRows]=useState<GrowthRecord[]>([])
  const [error,setError]=useState('')
  const [edit,setEdit]=useState<Edit>()
  const [term,setTerm]=useState(currentTerm())
  const [carryTo,setCarryTo]=useState('')
  const [busy,setBusy]=useState(false)
  const [scope,setScope]=useState('')
  const {profileMap}=useApp()
  const toast=useToast()
  async function reload() {
    const [items,events]=await Promise.all([listGrowth(),api<{items:EventItem[]}>('/api/events')])
    // 保留申请日程原有入口。负编号只在列表展示时用，避免和成长记录重号。
    for(const e of events.items) {
      items.push({id:-Number(e.id),kind:'event',title:e.title,revision:0,updated_at:'',
        data:{due:e.starts_at.slice(0,10),time:e.starts_at.slice(11,16),until:e.ends_at?.slice(11,16),done:e.done}})
    }
    setRows(items)
    setError('')
    return items
  }
  useEffect(()=>{reload().then(items=>{
    const record=items.find(r=>String(r.id)===params.get('id'))
    if(record && ['policy','goal','semester'].includes(record.kind)) {
      if(record.kind==='goal')setTerm(record.data.term)
      if(record.kind==='semester')setTerm(record.title)
      begin(record.kind,record)
    }
  }).catch(e=>setError(e.message))},[params])
  const goals=rows.filter(r=>r.kind==='goal' && r.data.term===term)
  const semester=rows.find(r=>r.kind==='semester' && r.title===term)
  const policies=rows.filter(r=>r.kind==='policy')
  const terms=Array.from(new Set([currentTerm(),term,...rows.filter(r=>r.kind==='semester').map(r=>r.title),...rows.filter(r=>r.kind==='goal').map(r=>r.data.term)])).filter(Boolean)
  const used=goals.reduce((n,r)=>n+(r.data.done?0:Number(r.data.hours||0)),0)
  const budget=semester?.data.budget
  const open=goals.filter(g=>!g.data.done)
  const year=Number(term.slice(0,4))
  const next=term.endsWith('春')?year+' 秋':(year+1)+' 春'
  function begin(kind:string,row?:GrowthRecord) {
    const init:Form=kind==='goal'?{term,area:'课程',person:profileMap.name||'本人'}:
      kind==='policy'?{school:profileMap.undergrad_school,major:profileMap.major,active:false}:
      {title:term}
    setEdit({kind,row,form:row?{...row.data,title:row.title}:init})
  }
  async function run(action:()=>Promise<unknown>) {
    if(busy)return
    setBusy(true)
    try {
      await action()
      setEdit(undefined)
      await reload()
      toast.push('已保存','ok')
    } catch(e:any) {toast.push(e.message,'err')}
    finally {setBusy(false)}
  }

  function save() {
    if(!edit)return
    const {kind,row,form}=edit
    const {title,...data}=form
    run(async()=>{
      if(kind==='semester' && rows.some(r=>r.kind===kind && r.title===title.trim() && r.id!==row?.id))throw Error('该学期已存在')
      if(kind==='goal' && data.until && (!data.time || data.until<=data.time))throw Error('请检查任务起止时间')
      if(kind==='policy' && data.start && data.end && data.start>data.end)throw Error('请检查政策有效期')
      if(kind==='policy' && data.active && !data.clause?.trim())throw Error('请核对条款原文')
      if(kind==='policy' && row) data.history=[...(row.data.history||[]),{...row.data,history:undefined,title:row.title,at:row.updated_at}]
      await saveGrowth(kind,title,data,row)
      if(kind==='semester')setTerm(title.trim())
    })
  }
  // 结转时留下原学期快照。新目标另排时间，避免沿用旧学期的截止日期。
  function carry(row:GrowthRecord) {
    const target=carryTo || (Number.isFinite(year)?next:'')
    if(!target?.trim() || target.trim()===term)return
    run(()=>batchGrowth([{...row,data:{...row.data,done:true,carried:target.trim()}},
      {kind:'goal',title:row.title,data:{...row.data,term:target.trim(),due:'',time:'',until:'',from:row.id}}]))
  }
  const fields=edit?.kind==='semester'?termFields:edit?.kind==='policy'?policyFields:goalFields
  const set=(key:string,value:any)=>edit && setEdit({...edit,form:{...edit.form,[key]:value}})
  return <div className="main-inner pl">
    <div className="page-head"><div className="grow"><h1>大学成长计划</h1><p className="page-desc">从本校细则出发，按学期安排时间、核对成果。</p></div>
      <Link className="btn" to="/study?tab=threshold"><BookOpenCheck size={15}/>资格测算</Link>
      <button className="btn primary" onClick={()=>begin(tab==='policy'?'policy':'goal')}><Plus size={16}/>{tab==='policy'?'新增条款':'新建目标'}</button></div>
    <div className="pl-tabs">{Object.entries(tabs).map(([key,label])=><button key={key} aria-pressed={tab===key} onClick={()=>setParams({tab:key})}>{key==='coach'&&<Sparkles size={15}/>}{label}</button>)}</div>
    {error&&<p role="alert">{error}</p>}
    {['plan','review'].includes(tab)&&<>
      <section className="pl-term"><div><div className="pl-row"><CalendarDays size={20}/>
        <select aria-label="选择学期" value={term} onChange={e=>setTerm(e.target.value)}>{terms.map(t=><option key={t}>{t}</option>)}</select>
        <button className="btn sm" onClick={()=>begin('semester',semester)}>学期设置</button>
        <button className="btn sm" onClick={()=>setEdit({kind:'semester',form:{title:Number.isFinite(year)?next:''}})}>新学期</button></div>
        <h2>每周安排 {+used.toFixed(2)} 小时</h2>
        {budget?<><progress value={Math.min(used,+budget)} max={+budget||1}/><p>{used>+budget?'超出预算 '+Number((used-budget).toFixed(2))+' 小时':'可用 '+budget+' 小时，剩余 '+Number((budget-used).toFixed(2))+' 小时'}</p></>:<p>在学期设置里填写每周可用时间</p>}</div>
        <div><span>已完成目标</span><h2>{goals.length-open.length} / {goals.length}</h2><span>{semester?.data.review?'复盘日 '+semester.data.review:'待安排复盘日'}</span>
        {semester?.data.graduate&&<p>距离毕业 {Math.ceil((Date.parse(semester.data.graduate)-Date.parse(today()))/86400000)} 天</p>}</div></section>
      <div className="pl-row"><h2>{tab==='review'?'逐项复盘':'本学期目标'}</h2><Link to="/projects">更新项目进展 →</Link></div>
      {tab==='review'&&<label>结转到学期 <input className="input" value={carryTo} placeholder={Number.isFinite(year)?next:'请输入学期'} onChange={e=>setCarryTo(e.target.value)}/></label>}
      {!goals.length&&<p>从一个可衡量的目标开始，例如把专业课平均分从 85 提高到 88。</p>}
      {goals.map(r=><div className="pl-goal" key={r.id}>
        <button className="btn icon" aria-label={r.data.done?'重新打开':'完成目标'} disabled={busy||!!r.data.carried} onClick={()=>run(()=>saveGrowth(r.kind,r.title,{...r.data,done:!r.data.done},r))}>
          <Check size={16} color={r.data.done?'green':'#bcc5d5'}/></button>
        <div><b>{r.title}</b><p>{[r.data.area,(r.data.current||r.data.target)&&((r.data.current||'待填')+' → '+(r.data.target||'待填')),r.data.due,r.data.hours&&r.data.hours+' 小时/周',r.data.carried&&'已转至 '+r.data.carried].filter(Boolean).join('　')}</p><small>{r.data.note}</small></div>
        <button className="btn sm" onClick={()=>begin('goal',r)}>调整</button>
        {tab==='review'&&!r.data.done&&<button className="btn sm" disabled={busy} onClick={()=>carry(r)}>结转</button>}</div>)}
      {tab==='review'?<div className="card"><h3>学期总结</h3><p>{semester?.data.summary||'回顾实际完成值、缺少的证明和下学期的重点。'}</p>
        <button className="btn" onClick={()=>begin('semester',semester)}>填写复盘</button></div>:
        <><h2>接下来要做</h2><Deadlines rows={rows} limit={6}/></>}
    </>}
    {tab==='calendar'&&<Deadlines rows={rows}/>}
    {tab==='coach'&&<GrowthCoach rows={rows} term={term} reload={reload}/>}
    {tab==='policy'&&<>
      <GrowthImport textMode fields={{clause:'条款原文'}} onRows={pages=>run(()=>batchGrowth(pages.map(page=>({
        kind:'policy',title:page.source||'待核对条款',data:{...page,active:false,school:profileMap.undergrad_school,major:profileMap.major}
      }))))}/>
      <div className="pl-row"><input className="input" aria-label="筛选细则" placeholder="搜索学校、学院、届别或条款" value={scope} onChange={e=>setScope(e.target.value)}/>
        <Link className="btn" to="/study?tab=studyRule">配置计分规则</Link></div>
      <p>导入后逐页核对，将门槛、加分项和例外分别设为条款，再到测算页选择依据。</p>
      {policies.filter(r=>[r.title,...Object.values(r.data)].join(' ').includes(scope)).map(r=>{
        const d=r.data
        const conflicts=policies.filter(p=>p.id!==r.id&&d.topic&&p.data.topic===d.topic&&p.data.year===d.year&&p.data.school===d.school&&p.data.clause!==d.clause)
        return <section className="card" key={r.id}>
          <div className="pl-row"><h3>{r.title}</h3><b>{d.active?'已核对':'待核对'}</b>
            <button className="btn sm" onClick={()=>begin('policy',r)}>核对原文</button>
            <Link to={'/growth?tab=coach&select='+r.id}>AI 解读</Link></div>
          <p>{[d.school,d.college,d.major,d.year,d.issuer,d.source].filter(Boolean).join(' · ')}</p>
          <p className="pl-text">{d.clause}</p>
          {d.materialId&&<a download href={fileUrl('/api/materials/'+d.materialId+'/file?version='+d.versionId)}>查看原件 · 版本 {d.versionId}</a>}
          {conflicts.map(p=><details key={p.id}><summary className="pl-late">同主题存在不同条款 · {p.title}</summary>{p.data.clause}</details>)}
          {d.history?.length>0&&<details><summary>查看之前的条款</summary>{d.history.map((v:Form,i:number)=><p key={i}>{v.at} · {v.title} · {v.clause}</p>)}</details>}
        </section>
      })}
    </>}
    <Modal title={edit?.kind==='goal'?'学期目标':edit?.kind==='policy'?'政策核对':'学期设置'} open={!!edit} onClose={()=>setEdit(undefined)}>
      {edit&&<form className="pl-form" onSubmit={e=>{e.preventDefault();save()}}>
        {Object.entries(fields).map(([key,label])=>{
          const type=['due','start','end','graduate','review'].includes(key)?'date':['time','until'].includes(key)?'time':['budget','hours'].includes(key)?'number':key==='url'?'url':'text'
          const options=key==='area'?modules:key==='term'?terms:undefined
          const long=['clause','summary','note','basis'].includes(key)
          const props={value:edit.form[key]||'',onChange:(e:any)=>set(key,e.target.value),required:key==='title'||key==='term'}
          return <label key={key} className={long?'pl-wide':''}>{label}
            {options?<select className="select" {...props}>{options.map(o=><option key={o}>{o}</option>)}</select>:
              long?<textarea className="textarea" rows={key==='clause'?7:3} {...props}/>:
              <input className="input" type={type} min={type==='number'?0:undefined} max={type==='number'?168:undefined} step={type==='number'?0.25:undefined} readOnly={!!edit.row&&edit.kind==='semester'&&key==='title'} {...props}/>}</label>
        })}
        {edit.kind==='policy'&&<label className="pl-wide"><input type="checkbox" checked={!!edit.form.active} onChange={e=>set('active',e.target.checked)}/> 已核对适用范围和条款</label>}
        <div className="pl-row pl-wide"><button disabled={busy} className="btn primary">保存</button>
          {edit.row&&edit.kind!=='semester'&&<button type="button" disabled={busy} className="btn danger" onClick={()=>{if(window.confirm('确定删除这条记录？'))run(()=>deleteGrowth(edit.row!))}}>删除</button>}</div>
      </form>}
    </Modal>
  </div>
}

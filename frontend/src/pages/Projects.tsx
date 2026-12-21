import React, { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Plus, Download, ArrowUp, ArrowDown } from 'lucide-react'
import { Modal, useToast } from '../components/ui'
import { api, TOKEN, fileUrl } from '../lib/api'
import { listGrowth, batchGrowth, saveGrowth, type GrowthRecord as Row } from '../lib/growth'
import type { Material } from '../lib/types'
import { deadlines, examChoice, workTime, type Fields } from '../lib/projects'
import { categories, forms, inputType } from '../lib/projectForms'
import { currentTerm } from '../lib/planning'
import '../styles/projects.css'

type Draft = { type: string, row?: Row, parent?: Row, source?: Row, catalog?: Row }
const split = (s:string='') => s.split(' ').filter(Boolean)
const today = () => new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10)
const hours = (m:number) => +(m/60).toFixed(2)
const closed = ['退赛','未晋级','取消','中止','归档']

// 输入窗口按业务类型铺开。已交稿件和证明绑定到具体版本。
function Editor({draft,rows,materials,close,saved}:{draft:Draft,rows:Row[],materials:Material[],close:()=>void,saved:(r:Row[])=>void}) {
  const {type,row,parent,source,catalog}=draft
  const base=row?.data || source?.data || {}
  const [states,layout]=forms[type]
  const [title,setTitle]=useState(row?.title || catalog?.data.name || (source ? source.title+' · 新一轮' : ''))
  const [state,setState]=useState(row?.data.state || split(states)[0])
  const [fields,setFields]=useState<Fields>(()=>row?.data.fields || (catalog?{赛道:catalog.data.track,组别:catalog.data.group,届别:catalog.data.year}:source?{作者顺序:base.fields.作者顺序,分工:base.fields.分工}:{}))
  const [term,setTerm]=useState(base.term||parent?.data.term||currentTerm())
  const [refs,setRefs]=useState<number[]>(row?.data.refs || (source?[source.id]:[]))
  const [files,setFiles]=useState<string[]>(row?.data.files || [])
  const [finished,setFinished]=useState<string[]>(row?.data.finished || [])
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const count = (fields.队员及角色||'').split(/[\n、,，]/).filter(x=>x.trim()).length
  const over = count>Number(fields.人数上限||Infinity)
  const crossSchool = fields.跨校限制==='限本校' && fields.队伍范围==='跨校'
  const mentorOptions = rows.filter(r=>r.kind==='projectEntry' && r.data.projectId===row?.id && r.data.type==='导师沟通')
  const pickMentor=(id:number)=>{
    const mentor=mentorOptions.find(r=>r.id===id)
    if(!mentor) return
    const f=mentor.data.fields
    setFields({...fields,方向:f.方向,意向导师:f.意向导师,联系日期:f.联系日期,导师回复:f.导师回复,下次跟进:f.下次跟进})
    setRefs([...new Set([...refs,id])])
  }
  const history = row?.data.history || []
  const set=(k:string,v:string)=>setFields({...fields,[k]:v})

  async function save() {
    setBusy(true)
    try {
      if(crossSchool) throw Error('该竞赛限本校参加，请核对队员学校')
      if(over) throw Error('队伍超出人数上限，请核对成员')
      if(type==='签到') {
        if(!fields.签到 || (!fields.签退 && state==='完成')) throw Error('请填写签到时间，完成时补齐签退')
        workTime([fields])
      }
      if(type==='报告' && state==='核准' && rows.some(r=>r.kind==='projectEntry' && r.id!==row?.id && r.data.projectId===parent?.id && r.data.type==='报告' && r.data.term===term && r.data.state==='核准')) throw Error('该活动本学期已有核准报告，请更正原报告，避免重复计时')
      if(split(layout).some(k=>inputType(k)==='number' && Number(fields[k])<0)) throw Error('人数、时长和分数应为非负数')
      if(type==='报告' && state==='核准' && !fields.核定工时) throw Error('请填写核定工时')
      if(fields.开始日期 && fields.结束日期 && fields.开始日期>fields.结束日期) throw Error('结束日期早于开始日期')
      const reminders=deadlines(fields,state)
      if(type==='社会实践' && ['已立项','执行中'].includes(state) && (!fields.走访日期 || !fields.结项日期)) throw Error('请填写走访日期和结项日期，便于生成两项提醒')
      if(type==='赛程' && state==='晋级' && fields.下一轮日期) reminders.push({title:'准备下一轮',due:fields.下一轮日期})
      if(type==='论文' && state==='返修' && !fields.截止日期) throw Error('请输入返修截止日期')
      if(fields.奖项 && !fields.证书编号 && !fields.申报截止 && !closed.includes(state)) reminders.push({title:'补齐证书',due:today()})
      const data={
        type,state,term,fields,refs,files,projectId:parent?.id,finished,
        deadlines:closed.includes(parent?.data.state)?[]:reminders.filter(a=>!finished.includes(a.title+a.due)),
        catalogId:catalog?.id||row?.data.catalogId, catalog:catalog?.data||row?.data.catalog,
        history:row?[...history,{title:row.title,state:base.state,fields:base.fields,files:base.files,at:row.updated_at}]:[]
      }
      const changes: Parameters<typeof batchGrowth>[0]=[{kind:parent?'projectEntry':'project',title:title.trim(),data,id:row?.id,revision:row?.revision}]
      // 终止主活动时批量关闭剩余日程。正常结题保留论文与专利的独立期限。
      if(row && !parent && closed.includes(state)) {
        for(const child of rows.filter(r=>r.kind==='projectEntry' && r.data.projectId===row.id && r.data.deadlines?.length))
          changes.push({...child,data:{...child.data,deadlines:[]}})
      }
      saved(await batchGrowth(changes))
    } catch(e:any) {setError(e.message)}
    finally {setBusy(false)}
  }

  return <Modal wide open title={(row?'编辑':'新增')+type} onClose={close}
    footer={<>{error && <span role="alert">{error}</span>}<button className="btn" onClick={close}>取消</button><button className="btn primary" disabled={!title.trim()||busy||over} onClick={save}>保存记录</button></>}>
    <div className="pj-grid">
      <label>名称<input autoFocus value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <label>阶段<select value={state} onChange={e=>setState(e.target.value)}>{split(states).map(s=><option key={s}>{s}</option>)}</select></label>
      <label>学期<input value={term} placeholder="如 2026 秋" onChange={e=>setTerm(e.target.value)}/></label>
      {type==='科研' && mentorOptions.length>0 && <label>沿用沟通记录<select value="" onChange={e=>pickMentor(+e.target.value)}><option value="">选择导师和方向</option>{mentorOptions.map(m=><option key={m.id} value={m.id}>{m.data.fields.意向导师} · {m.title}</option>)}</select></label>}
      {split(layout+' 个人贡献 备注说明').map(k=>{
        const input=inputType(k)
        const props={value:fields[k]||'',onChange:(e:React.ChangeEvent<HTMLInputElement|HTMLTextAreaElement>)=>set(k,e.target.value)}
        return <label key={k}>{k}{k==='队员及角色' && <small>（每行一人，含自己）{count} 人 {over?'超出上限':''}</small>}
          {input==='textarea'?<textarea rows={3} {...props}/>:['跨校限制','队伍范围','活动类型'].includes(k)?<select value={fields[k]||''} onChange={e=>set(k,e.target.value)}><option value="">请选择</option>{split(k==='跨校限制'?'限本校 允许跨校 待确认':k==='队伍范围'?'本校 跨校':'调研 支教 志愿服务 校内实践').map(a=><option key={a}>{a}</option>)}</select>:<input type={input} {...props}/>}</label>
      })}
      <label>通用材料 · 多选固定版本<select multiple value={files} onChange={e=>setFiles(Array.from(e.target.selectedOptions,o=>o.value))}>
        {materials.flatMap(m=>m.versions.map(v=><option key={v.id} value={m.id+'/'+v.id}>{m.name} · 第 {v.version_no} 版</option>))}
      </select></label>
      <label>关联经历或实验 · 可多选<select multiple value={refs.map(String)} onChange={e=>setRefs(Array.from(e.target.selectedOptions,o=>Number(o.value)))}>
        {rows.filter(r=>r.id!==row?.id && ['project','projectEntry'].includes(r.kind)).map(r=><option key={r.id} value={r.id}>{r.data.type} · {r.title}</option>)}
      </select></label>
    </div>
    {row && <fieldset className="pj-notices"><legend>勾选已完成的日程，改期后会重新提醒</legend>
      {[...new Set<string>([...finished,...row.data.deadlines.map((a:{title:string,due:string})=>a.title+a.due)])].map(item=><label key={item}>
        <input type="checkbox" checked={finished.includes(item)} onChange={e=>setFinished(e.target.checked?[...finished,item]:finished.filter(x=>x!==item))}/>
        {item.slice(0,-10)} · {item.slice(-10)}
      </label>)}
      {!finished.length&&!row.data.deadlines.length && '暂无提醒'}
    </fieldset>}
    {history.length>0 && <details><summary>历史版本（{history.length}）</summary>{history.map((h:any,i:number)=><p key={i}>{h.at} · {h.title} · {h.state}　{Object.entries(h.fields).filter(([,v])=>v).map(([k,v])=>k+' '+v).join(' / ')} <Files files={h.files} materials={materials}/></p>)}</details>}
  </Modal>
}

function Files({files=[],materials}:{files:string[],materials:Material[]}) {
  return <>{files.map(key=>{
    const [id,vid]=key.split('/').map(Number)
    const v=materials.find(m=>m.id===id)?.versions.find(v=>v.id===vid)
    return v?<a className="btn sm" key={key} download={v.original_name} href={fileUrl('/api/materials/'+id+'/file?version='+vid)}>{v.original_name} · 第 {v.version_no} 版</a>:<span key={key}>材料版本已移除</span>
  })}</>
}

function Practice({rows}:{rows:Row[]}) {
  const [term,setTerm]=useState('')
  const scope=rows.filter(r=>!term||r.data.term===term)
  const t=workTime(scope.filter(r=>r.data.type==='签到').map(r=>r.data.fields))
  const approved=scope.filter(r=>r.data.type==='报告' && r.data.state==='核准')
  const sum=(key:string)=>approved.reduce((n,r)=>n+Number(r.data.fields[key]||0),0)
  return <details className="pj-strip"><summary>实到 {hours(t.elapsed)} 小时　重叠 {hours(t.overlap)} 小时　待补 {t.missing} 次　核准 {sum('核定工时')} 小时</summary>
    <select aria-label="统计学期" value={term} onChange={e=>setTerm(e.target.value)}><option value="">全部学期</option>{[...new Set(rows.map(r=>r.data.term).filter(Boolean))].map(v=><option key={v}>{v}</option>)}</select>
    <p>已核准报告申报 {sum('申报工时')} 小时，差额 {+(sum('申报工时')-sum('核定工时')).toFixed(2)} 小时。重叠时段按一次统计，请在签到记录核对归属。</p>
    {Object.entries(t.days).map(([d,m])=><span key={d}>{d}　{hours(m)} 小时　</span>)}
  </details>
}

function Exams({rows}:{rows:Row[]}) {
  const [date,setDate]=useState(today()), [latest,setLatest]=useState(false)
  const all=rows.filter(r=>r.data.type==='考试记录').map(r=>r.data.fields)
  const best=examChoice(all,date,latest)
  return <div className="pj-strip">申请截止 <input type="date" value={date} onChange={e=>setDate(e.target.value)}/>
    <select aria-label="取分方式" value={latest?'最近':'最高'} onChange={e=>setLatest(e.target.value==='最近')}><option>最高</option><option>最近</option></select>
    {best?best.考试日期+' · '+best.成绩+' 分':'暂无有效成绩'}　{all.filter(f=>f.有效期至 && f.有效期至<date).length} 项已过期</div>
}

type Part={id:number,title:string,revision:number,text:string}
function Resume({rows,saved}:{rows:Row[],saved:(r:Row[])=>void}) {
  const [title,setTitle]=useState('个人简历')
  const [school,setSchool]=useState('')
  const [parts,setParts]=useState<Part[]>([])
  const [busy,setBusy]=useState(false)
  const toast=useToast()
  function add(r:Row) {
    const f=r.data.fields || {}
    const text=[r.title,f.职务,f.岗位,f.开始日期,f.结束日期,f.个人贡献,f.结果,f.奖项,f.结题成果].filter(Boolean).join('　')
    setParts([...parts,{id:r.id,title:r.title,revision:r.revision,text}])
  }
  function move(i:number,d:number) {
    const next=parts.slice()
    next.splice(i+d,0,...next.splice(i,1))
    setParts(next)
  }
  async function save(pdf:boolean) {
    setBusy(true)
    try {
      const r=await saveGrowth('resume',title,{parts,school})
      saved([r])
      if(!pdf) return
      const res=await fetch('/api/projects/resume',{method:'POST',headers:{'Content-Type':'application/json','X-Byq-Token':TOKEN},
        body:JSON.stringify({title,content:parts.map(p=>p.text).join('\n\n')})})
      if(!res.ok) throw Error((await res.json()).error || '导出失败')
      const a=document.createElement('a')
      a.href=URL.createObjectURL(await res.blob())
      a.download=(school?school+'-':'')+title+'.pdf'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    } catch(e:any) {toast.push(e.message,'err')}
    finally {setBusy(false)}
  }
  const disabled=busy || !title.trim() || !parts.some(p=>p.text.trim())
  return <div className="pj-body">
    <div><h3>已保存的版本</h3>{rows.filter(r=>r.kind==='resume').map(r=><button key={r.id} className="pj-item" onClick={()=>{setTitle(r.title);setSchool(r.data.school||'');setParts(r.data.parts)}}>{r.data.school}　{r.title}<small>{r.updated_at}</small></button>)}</div>
    <div className="pj-paper">
      <label>目标院校或用途（仅用于版本管理）<input placeholder="如 甲校 · 科研方向" value={school} onChange={e=>setSchool(e.target.value)}/></label>
      <label>简历标题<input maxLength={80} value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <div className="pj-bar"><select value="" aria-label="选入经历" onChange={e=>add(rows.find(r=>r.id===+e.target.value)!)}>
        <option value="" disabled>从经历与成果选入…</option>
        {rows.filter(r=>['project','projectEntry','achievement'].includes(r.kind)&&!parts.some(p=>p.id===r.id)).map(r=><option key={r.id} value={r.id}>{r.data.type||'成果'} · {r.title}</option>)}
      </select><button className="btn" onClick={()=>setParts([...parts,{id:-Date.now(),title:'自填段落',revision:1,text:''}])}>自填段落</button></div>
      {parts.map((p,i)=><div key={p.id}>
        <div className="pj-bar">{p.title} · 第 {p.revision} 版
          <button className="btn sm" disabled={!i} aria-label="上移" onClick={()=>move(i,-1)}><ArrowUp size={14}/></button>
          <button className="btn sm" disabled={i===parts.length-1} aria-label="下移" onClick={()=>move(i,1)}><ArrowDown size={14}/></button>
          <button className="btn sm" onClick={()=>setParts(parts.filter(x=>x!==p))}>移出</button></div>
        <textarea rows={4} value={p.text} onChange={e=>setParts(parts.map(x=>x===p?{...x,text:e.target.value}:x))}/>
      </div>)}
      <div className="pj-bar"><button className="btn" disabled={disabled} onClick={()=>save(false)}>另存新版本</button>
      <button className="btn primary" disabled={disabled} onClick={()=>save(true)}><Download size={15}/>保存并导出 PDF</button></div>
    </div>
  </div>
}

export default function Projects() {
  const [params,change]=useSearchParams()
  const [rows,setRows]=useState<Row[]>([])
  const [materials,setMaterials]=useState<Material[]>([])
  const [type,setType]=useState('竞赛')
  const [active,setActive]=useState(0)
  const [query,setQuery]=useState('')
  const [draft,setDraft]=useState<Draft>()
  const [busy,setBusy]=useState(true)
  const toast=useToast()
  const projects=rows.filter(r=>r.kind==='project')
  const visible=projects.filter(r=>r.data.type===type && (r.title+r.data.state+r.data.term).includes(query))
  const current=visible.find(r=>r.id===active)||visible[0]
  const entries=rows.filter(r=>r.kind==='projectEntry' && r.data.projectId===current?.id)

  useEffect(()=>{
    let ignore=false
    Promise.all([listGrowth(),api('/api/materials')]).then(([all,m])=>{
      if(ignore) return
      setRows(all);setMaterials(m.items)
      const catalog=all.find(r=>r.kind==='catalog'&&r.id===Number(params.get('catalog')))
      if(catalog) {setType('竞赛');setDraft({type:'竞赛',catalog})}
      const target=all.find(r=>r.id===Number(params.get('id')))
      const project=target?.kind==='project'?target:all.find(r=>r.id===target?.data.projectId)
      if(project) {setActive(project.id);setType(project.data.type)}
      if(target?.kind==='resume') setType('简历')
    }).catch(e=>!ignore&&toast.push(e.message,'err')).finally(()=>!ignore&&setBusy(false))
    return ()=>{ignore=true}
  },[params])

  useEffect(()=>{
    if(params.has('id')&&!busy) document.getElementById('project-'+params.get('id'))?.scrollIntoView({block:'nearest'})
  },[busy,params])

  function close() {
    setDraft(undefined)
    if(params.has('catalog')) change({}, {replace:true})
  }
  function saved(changes:Row[]) {
    setRows(old=>[...changes,...old.filter(r=>!changes.some(c=>c.id===r.id))])
    if(changes[0].kind==='project') {setActive(changes[0].id);setQuery('')}
    toast.push('已保存','ok')
    close()
  }

  async function promote(r:Row) {
    const exists=rows.find(x=>x.kind==='achievement' && x.data.sourceId===r.id)
    const f=r.data.fields
    try {
      saved([await saveGrowth('achievement',f.奖项?r.title+' · '+f.奖项:r.title,{
        projectId:current.id,sourceId:r.id,category:type,certificate:f.证书编号||f.申请号||'',files:r.data.files,contribution:f.个人贡献
      },exists)])
    } catch(e:any) {toast.push(e.message,'err')}
  }
  function display(r:Row) {
    const d=r.data, parent=r.kind==='projectEntry'?current:undefined
    const area=parent?.data.type||d.type
    const role=area==='竞赛'?'竞赛规划':area==='科研'?'科研指导':'实践与履历'
    const c=d.catalog
    const recorded=rows.find(x=>x.kind==='achievement'&&x.data.sourceId===r.id)
    return <article className="pj-paper" id={'project-'+r.id} key={r.id}>
      <div className="pj-bar"><small>{d.type}　{d.term}</small><b>{d.state}</b>
        <button className="btn sm" onClick={()=>setDraft({type:d.type,row:r,parent})}>编辑与历史</button>
      </div>
      <h3>{r.title}</h3>
      {c && <p>报名时目录 · { [c.issuer,c.edition,c.category,c.level,c.track,c.group,c.source].filter(Boolean).join(' / ') }</p>}
      <dl>{Object.entries(d.fields as Fields).filter(([,v])=>v).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {d.deadlines?.map((a:any)=><span className="pj-due" key={a.title}>{a.title}　{a.due}</span>)}
      <Files files={d.files} materials={materials}/>
      {d.refs?.map((id:number)=>{
        const ref=rows.find(r=>r.id===id)
        return ref && <button key={id} className="btn ghost sm" onClick={()=>setDraft({row:ref,type:ref.data.type,parent:projects.find(p=>p.id===ref.data.projectId)})}>回查 · {ref.title}</button>
      })}
      <div className="pj-bar">
        {['论文','赛程'].includes(d.type) && <button className="btn soft" onClick={()=>setDraft({type:d.type,source:r,parent})}>{d.type==='论文'?'转投新一轮':'新增下一轮'}</button>}
        <button className="btn sm" onClick={()=>promote(r)}>{recorded?'更新成果':'收录为成果'}</button>
        <Link className="btn sm" to={'/ai?role='+role+'&select='+r.id}>请 AI 分析</Link>
        {recorded && <Link to={'/study?tab=claim&achievement='+recorded.id}>发起认定 →</Link>}
      </div>
    </article>
  }
  return <div className="main-inner pj">
    <div className="page-head"><div className="grow"><h1>项目与经历</h1><div className="page-desc">跟踪每轮进度，留存提交版本，挑选成果写入简历。</div></div>
      <Link className="btn" to="/schedule?tab=growth">成长待办</Link>
      {type!=='简历' && type!=='成果中心' && <button className="btn primary" onClick={()=>setDraft({type})}><Plus size={16}/>新增{type}</button>}
    </div>
    <div className="pj-tabs">{[...categories,'成果中心','简历'].map(k=><button key={k} aria-pressed={type===k} onClick={()=>{setType(k);setQuery('')}}>{k}</button>)}</div>
    {busy?'正在读取…':type==='简历'?<Resume rows={rows} saved={saved}/>:type==='成果中心'?<>
      <input type="search" className="input" placeholder="按成果、类别或证书编号查找" value={query} onChange={e=>setQuery(e.target.value)}/>
      {!rows.some(r=>r.kind==='achievement')&&<p>在项目或过程记录中选择「收录为成果」，即可在这里核对证明并申报。</p>}
      {rows.filter(r=>r.kind==='achievement'&&[r.title,r.data.category,r.data.certificate].join(' ').includes(query)).map(r=>
        <article className="pj-paper" key={r.id}><h3>{r.title}</h3>
          <p>{r.data.category}　{r.data.certificate||'待补证书编号'}　{r.data.contribution}</p>
          <Files files={r.data.files} materials={materials}/>
          <div className="pj-bar">
            <Link to={'/projects?id='+r.data.sourceId}>回查经历</Link>
            <Link to={'/study?tab=claim&achievement='+r.id}>发起认定</Link>
            {rows.filter(c=>c.kind==='claim'&&c.data.achievementId===r.id).map(c=>
              <Link key={c.id} to={'/study?tab=claim&id='+c.id}>{c.data.batch} · {c.data.state}</Link>)}
          </div></article>)}
    </>:<>
      {type==='社会实践' && <Practice rows={rows.filter(r=>r.kind==='projectEntry' && ['签到','报告'].includes(r.data.type))}/>}
      <div className="pj-body"><aside>
        <input type="search" placeholder="查名称、阶段或学期" value={query} onChange={e=>setQuery(e.target.value)}/>
        {visible.map(r=><button className="pj-item" key={r.id} aria-pressed={current.id===r.id} onClick={()=>setActive(r.id)}>{r.title}<small>{r.data.state}　{r.data.term}</small></button>)}
      </aside>
      {current?<div>
        {display(current)}
        {type==='英语及资格' && <Exams rows={entries}/>}
        <div className="pj-bar">{split(forms[type]?.[2]).map(k=><button key={k} className="btn soft sm" onClick={()=>setDraft({type:k,parent:current})}>＋{k}</button>)}</div>
        {entries.map(display)}
      </div>:<div className="pj-paper"><h3>{query?'没有匹配的记录':'开始记录'+type}</h3><p>{split(forms[type][0]).slice(0,6).join(' → ')}</p><p>用右上角按钮建立第一条记录，之后可以追加过程和证明材料。</p></div>}
      </div></>}
    {draft && <Editor key={draft.row?.id || draft.type} draft={draft} rows={rows} materials={materials} close={close} saved={saved}/>}
  </div>
}

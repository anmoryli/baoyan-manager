import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Sparkles } from 'lucide-react'
import { api } from '../lib/api'
import { followTurn, stopTurn, type Preview } from '../lib/assistant'
import { batchGrowth, GrowthRecord, saveGrowth } from '../lib/growth'
import { labels, sourceLink, studyInput, today } from '../lib/planning'

const prompts=[
  '根据本周安排和时间预算，指出冲突，给出按优先级排序的任务。',
  '逐条对比政策原文，提取适用届别、资格条件、例外和计分规则。',
  '结合专业与年级推荐匹配的竞赛，列出报名依据、分工和备赛计划。',
  '根据测算结果解释绩点波动、重修和选课影响，找出资格缺口。',
  '依据实验和文献记录起草科研周报，整理返修意见和下一步。',
  '按日志整理实践报告、实习总结与简历段落，逐段标出资料编号。',
  '根据申请截止时间和个人经历，制定材料补齐和面试准备计划。'
]
// 从允许预览的字段中摘取片段，名单、联系方式、证明和研究附件不随记录发送。
function snippet(r:GrowthRecord) {
  const d=r.data
  const keys=['term','area','budget','hours','due','time','until','current','target','note','type','state','year','topic','clause','source',
    'category','score','credit','gpa','place','total','scope','track','group','level','requirement','notice','deadline','value','policy','weight','mapping']
  const fields=keys.filter(k=>d[k]!==undefined && typeof d[k]!=='object').map(k=>k+'='+d[k])
  for(const k of ['研究问题','方法','结果','本周进展','下一步','审稿意见','服务内容','调研资料','工作内容','贡献','奖项','级别']){
    if(d.fields?.[k])fields.push(k+'='+d.fields[k])
  }
  if(Array.isArray(d.deadlines))for(const task of d.deadlines)fields.push(task.title+' '+task.due)
  if(r.kind==='studySnapshot')fields.push(JSON.stringify(d.result?.scenarios))
  if(r.kind==='resume')for(const part of d.parts)fields.push(part.text)
  return ['[资料'+r.id+'] '+r.title,...fields].join(' · ')
}
type Props={rows:GrowthRecord[],term:string,reload:()=>Promise<GrowthRecord[]>}
export default function GrowthCoach({rows,term,reload}:Props){
  const [params]=useSearchParams()
  const [keyword,search]=useState('')
  const [selected,select]=useState<number[]>(params.get('select')?[Number(params.get('select'))]:[])
  const [question,ask]=useState(prompts[0])
  const [metrics,setMetrics]=useState(false)
  const [preview,setPreview]=useState<Preview>()
  const [live,setLive]=useState('')
  const [partial,setPartial]=useState('')
  const [memory,setMemory]=useState(true)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [choice,choose]=useState<number>()
  const [targets,setTargets]=useState<Record<string,number>>({})
  const reports=rows.filter(r=>r.kind==='advice')
  const report=reports.find(r=>r.id===choice)||reports[0]
  const sources=rows.filter(r=>selected.includes(r.id))
  useEffect(()=>{setPreview(undefined)},[selected,question,metrics,memory])
  async function run(work:()=>Promise<void>){
    if(busy)return
    setBusy(true);setError('')
    try{await work()}catch(e:any){setError(e.message)}finally{setBusy(false)}
  }
  function prepare(){
    run(async()=>{
      const lines=[question,'日期 '+today(),...sources.map(snippet)]
      if(metrics){
        const r=await api('/api/study/calculate',{body:studyInput(rows)})
        lines.push('[测算] '+JSON.stringify({学期:r.terms,目标:r.goal,方案:r.scenarios}))
      }
      const r=await api('/api/assistant/preview',{body:{role:'成长助手',memory,question:lines.join('\n')}})
      setPreview({...r.preview,question})
    })
  }
  function send(){
    if(!preview)return
    run(async()=>{
      const {id}=await api('/api/assistant/runs',{body:{...preview,consent:true}})
      setLive(id);setPartial('');setPreview(undefined)
      const resultTurn=await followTurn(id,t=>setPartial(t.answer)).finally(()=>setLive(''))
      if(resultTurn.status!=='done')throw Error(resultTurn.error||'已停止生成')
      const answer=resultTurn.answer
      setPartial('')
      const tasks=answer.split('\n').filter((s:string)=>/^任务\|[^|]+\|/.test(s.trim())).map((s:string)=>{
        const [,title,date]=s.trim().split('|')
        return {title:title.trim(),due:/^\d{4}-\d{2}-\d{2}$/.test(date)?date:''}
      })
      const goals=sources.filter(r=>r.kind==='goal'&&!r.data.done).map(r=>({id:r.id,title:r.title,revision:r.revision,due:r.data.due||''}))
      const result=await saveGrowth('advice',question.trim().slice(0,80),{...preview,answer,tasks,term,sources:selected,goals,accepted:[]})
      choose(result.id);setPreview(undefined);await reload()
    })
  }
  // 建议与新建目标同时落库。用同一份修订号挡住重复点击或旧页面提交。
  function apply(i:number,undo:boolean){
    run(async()=>{
      const task=report.data.tasks[i]
      const accepted=(report.data.accepted as number[]).filter(n=>n!==i)
      const changes={...report.data.changes}
      const target=undo?changes[i]:report.data.goals?.find((g:any)=>g.id===targets[report.id+'-'+i])
      // 只有提问时选中的未完成目标允许改期，并且必须仍是预览时的版本。
      if(target){
        const current=rows.find(r=>r.kind==='goal'&&r.id===target.id)
        if(!current||current.revision!==target.revision || current.data.done)
          throw Error('目标有变动。建议中的日期为 '+task.due+'，当前日期为 '+(current?.data.due||'未设置')+'，请重新核对。')
        if(undo)delete changes[i]
        else {
          accepted.push(i)
          changes[i]={...target,revision:current.revision+1}
        }
        await batchGrowth([{...report,data:{...report.data,accepted,changes}},
          {...current,data:{...current.data,due:undo?target.due:task.due}}])
        setTargets({...targets,[report.id+'-'+i]:0})
        await reload()
        return
      }
      const goal=rows.find(r=>r.kind==='goal' && r.data.advice===report.id && r.data.step===i)
      if(undo && (!goal||goal.revision!==1))throw Error('目标有后续变动，请到学期计划核对后手动调整。')
      if(!undo)accepted.push(i)
      const updated={...report,data:{...report.data,accepted}}
      if(undo){
        await api('/api/growth/undo',{body:{report:updated,goalId:goal!.id,step:i}})
      }else{
        await batchGrowth([updated,{kind:'goal',title:task.title,data:{area:'其他',term:report.data.term,advice:report.id,step:i,due:task.due}}])
      }
      await reload()
    })
  }
  return <div className="pl-coach"><section>
    <h2>选择本次使用的资料</h2>
    <p>先选择记录，再检查发送原文。预览时只查询模型配置，确认后才发送文字。</p>
    <input className="input" placeholder="按记录类型或名称筛选" value={keyword} onChange={e=>search(e.target.value)}/>
    <div className="pl-options">{rows.filter(r=>labels[r.kind] && (selected.includes(r.id)||(labels[r.kind]+r.title).includes(keyword)))
      .sort((a,b)=>Number(selected.includes(b.id))-Number(selected.includes(a.id))).slice(0,100).map(r=>
      <label key={r.id}><input type="checkbox" checked={selected.includes(r.id)} onChange={e=>select(e.target.checked?[...selected,r.id]:selected.filter(id=>id!==r.id))}/>{labels[r.kind]} · {r.title}</label>)}</div>
    <label><input type="checkbox" checked={metrics} onChange={e=>setMetrics(e.target.checked)}/> 附上绩点、目标与资格测算明细</label>
    <label><input type="checkbox" checked={memory} onChange={e=>setMemory(e.target.checked)}/> 引用相关长期记忆</label>
    <p><Link to="/ai">管理模型与记忆</Link></p>
    <select className="select" aria-label="常用问题" value={prompts.includes(question)?question:''} onChange={e=>ask(e.target.value)}>
      <option value="">自定义问题</option>{prompts.map(p=><option key={p}>{p}</option>)}</select>
    <textarea className="textarea" rows={3} aria-label="问题" value={question} onChange={e=>ask(e.target.value)}/>
    <button className="btn primary" disabled={busy||!question.trim()} onClick={prepare}><Sparkles size={15}/>预览发送内容 · {sources.length} 条</button>
    {preview&&<div className="card"><p>{preview.model} · {preview.destination}</p>
      <textarea aria-label="即将发送的文字" className="textarea" rows={9} maxLength={24000} value={preview.text} onChange={e=>setPreview({...preview,text:e.target.value})}/>
      <button className="btn primary" disabled={busy} onClick={send}>同意并发送本次文字</button>
      <button className="btn" disabled={busy} onClick={()=>setPreview(undefined)}>取消</button></div>}
    {error&&<p role="alert">{error}</p>}
    {live&&<button className="btn danger" onClick={()=>stopTurn(live).catch(e=>setError(e.message))}>停止生成</button>}
    {partial&&<p className="pl-text">{partial}</p>}
  </section><section><h2>建议与来源</h2>
    {!report?<p>回答会保存在本机。你可以逐项采纳任务，或撤销未修改的任务。</p>:<>
      <select className="select" aria-label="历史回答" value={report.id} onChange={e=>choose(+e.target.value)}>{reports.map(r=><option key={r.id} value={r.id}>{r.title} · {r.updated_at}</option>)}</select>
      <details><summary>回看发送内容</summary><p className="pl-text">{report.data.text}</p>
        {rows.filter(r=>report.data.sources.includes(r.id)).map(r=><p key={r.id}><Link to={sourceLink(r)}>[资料{r.id}] {r.title}</Link></p>)}</details>
      <div className="pl-text">{report.data.answer}</div>
      {report.data.tasks.map((t:any,i:number)=>{
        const key=report.id+'-'+i
        const accepted=report.data.accepted.includes(i)
        return <div className="pl-row" key={key}>{t.title} {t.due}
          {!accepted&&t.due&&report.data.goals?.length>0&&<select className="select" aria-label="采纳方式" value={targets[key]||0}
            onChange={e=>setTargets({...targets,[key]:Number(e.target.value)})}>
            <option value={0}>新增目标</option>
            {report.data.goals.map((g:any)=><option key={g.id} value={g.id}>{g.title} · {g.due||'未排期'} → {t.due}</option>)}
          </select>}
          {report.data.changes?.[i]&&<small>{report.data.changes[i].title} · 原日期 {report.data.changes[i].due||'未排期'}</small>}
          <button className="btn sm" disabled={busy} onClick={()=>apply(i,accepted)}>{accepted?'撤销采纳':targets[key]?'确认改期':'加入 '+report.data.term}</button>
        </div>
      })}
    </>}
  </section></div>
}

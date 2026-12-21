import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import type { Turn } from '../lib/assistant'
import { batchGrowth, listGrowth, saveGrowth } from '../lib/growth'
import { currentTerm } from '../lib/planning'

type Task = { title:string; due:string }
type Revision = { id:number; title:string; due:string; revision:number }

// 只识别独立的任务行，普通回答无需读写成长档案。
export function taskLines(answer:string):Task[] {
  const tasks:Task[]=[]
  for(const line of answer.split('\n')){
    const match=line.trim().match(/^(?:[-*]\s+|\d+[.、]\s*)?任务\s*[|｜]([^|｜]+)[|｜](.*)$/)
    if(!match)continue
    const title=match[1].trim(), date=match[2].trim()
    const due=/^\d{4}-\d{2}-\d{2}$/.test(date)&&Number.isFinite(Date.parse(date))&&new Date(date).toISOString().startsWith(date)?date:''
    if(title&&!tasks.some(t=>t.title===title&&t.due===due))tasks.push({title,due})
  }
  return tasks
}

export default function GrowthCoach({turn}:{turn:Turn}){
  const tasks=taskLines(turn.answer)
  return tasks.length?<Actions key={turn.id} turn={turn} tasks={tasks}/>:null
}

async function readPlan(turnId:string){
  const [reports,goals]=await Promise.all([listGrowth('advice'),listGrowth('goal')])
  return {report:reports.find(r=>r.data.turnId===turnId),goals}
}

function Actions({turn,tasks}:{turn:Turn;tasks:Task[]}){
  const [plan,setPlan]=useState<Awaited<ReturnType<typeof readPlan>>>()
  const [targets,setTargets]=useState<Record<number,number>>({})
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  useEffect(()=>{
    let active=true
    readPlan(turn.id).then(p=>{if(active)setPlan(p)}).catch(e=>{if(active)setError(e.message)})
    return ()=>{active=false}
  },[turn.id])

  async function apply(i:number,undo:boolean){
    if(!plan||busy)return
    setBusy(true);setError('')
    try{
      // 首次采纳才建建议。再次打开历史回答时复用它，后续写入带修订号。
      const fresh=await readPlan(turn.id)
      if(fresh.report?.revision!==plan.report?.revision||fresh.report?.id!==plan.report?.id){
        setPlan(fresh)
        throw Error('这条建议刚有变动，已刷新，请核对。')
      }
      const report=fresh.report??await saveGrowth('advice',turn.question.trim().slice(0,80)||'学期计划',
        {turnId:turn.id,tasks,term:currentTerm(),accepted:[],changes:{}})
      const task:Task=report.data.tasks[i]
      const accepted:number[]=report.data.accepted.filter((n:number)=>n!==i)
      if(!undo)accepted.push(i)
      const changes:Record<number,Revision>={...report.data.changes}
      const updated={...report,data:{...report.data,accepted,changes}}
      const target=undo?changes[i]?.id:targets[i]
      if(target){
        // 改期前核对用户选中时的版本，撤销时核对改期后的版本。
        const current=fresh.goals.find(r=>r.id===target)
        const revision=undo?changes[i].revision:plan.goals.find(r=>r.id===target)?.revision
        if(!current||current.data.done||current.revision!==revision){
          setPlan(fresh);setTargets({})
          throw Error('目标已变动，请重新核对日期。')
        }
        const due=undo?changes[i].due:task.due
        if(undo)delete changes[i]
        else changes[i]={id:target,title:current.title,due:current.data.due||'',revision:current.revision+1}
        await batchGrowth([updated,{...current,data:{...current.data,due}}])
      }else if(undo){
        const goal=fresh.goals.find(r=>r.data.advice===report.id&&r.data.step===i)
        if(!goal||goal.revision!==1)throw Error('目标已变动，请到成长计划核对。')
        await api('/api/growth/undo',{body:{report:updated,goalId:goal.id,step:i}})
      }else{
        await batchGrowth([updated,{kind:'goal',title:task.title,data:{
          area:'其他',term:report.data.term,advice:report.id,step:i,due:task.due
        }}])
      }
      setTargets({})
      setPlan(await readPlan(turn.id))
    }catch(e:any){setError(e.message)}
    finally{setBusy(false)}
  }

  const data=plan?.report?.data
  const goals=plan?.goals.filter(r=>!r.data.done&&(!plan.report||r.data.advice!==plan.report.id))||[]
  return <section aria-label="建议任务">
    {error&&<p role="alert">{error}</p>}
    {plan&&<><Link to="/growth">成长计划 · {data?.term||currentTerm()}</Link>
      {(data?.tasks||tasks).map((t:Task,i:number)=>{
        const accepted=data?.accepted.includes(i)
        const change:Revision|undefined=data?.changes[i]
        return <div key={i} style={{display:'flex',alignItems:'center',flexWrap:'wrap',gap:8,marginTop:8}}>
          <span>{t.title} {t.due}</span>
          {!accepted&&t.due&&goals.length>0&&<select className="select" aria-label="采纳方式" disabled={busy}
            value={targets[i]||0} onChange={e=>setTargets({...targets,[i]:Number(e.target.value)})}>
            <option value={0}>新增目标</option>
            {goals.map(g=><option key={g.id} value={g.id}>改期 · {g.title} · {g.data.due||'未排期'} → {t.due}</option>)}
          </select>}
          {change&&<small>{change.title} · 原日期 {change.due||'未排期'}</small>}
          <button className="btn sm" disabled={busy} onClick={()=>apply(i,!!accepted)}>
            {accepted?'撤销采纳':targets[i]?'确认改期':'加入计划'}
          </button>
        </div>
      })}
    </>}
  </section>
}

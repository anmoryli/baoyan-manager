import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { listGrowth, GrowthRecord } from '../lib/growth'
import { agenda, studyInput } from '../lib/planning'
import { sourceLink, today } from '../lib/planning'
import { ArrowUpRight } from 'lucide-react'
import type { EventItem } from '../lib/types'
import '../styles/planning.css'

function Deadlines({rows,events}:{rows:GrowthRecord[],events:EventItem[]}) {
  const list=agenda(rows)
  if(!list.length) return <p className="muted">暂无待办日期，给学期目标或项目添加截止时间后会显示在这里。</p>
  return <div className="pl-lines">{list.map(({row,due,title},i)=>{
    const days=Math.round((Date.parse(due.slice(0,10))-Date.parse(today()))/86400000)
    const clash=events.some(e=>!e.done && row.data.time && e.starts_at.slice(0,10)===due.slice(0,10) &&
      row.data.time<(e.ends_at?.slice(11,16)||'23:59') && e.starts_at.slice(11,16)<(row.data.until||'23:59')) || list.some(other=>other.row!==row && other.due===due && row.data.time && other.row.data.time &&
      row.data.time<(other.row.data.until||'23:59') && other.row.data.time<(row.data.until||'23:59'))
    return <Link key={i} to={sourceLink(row)}>
      <time className={days<=0?'pl-late':''}>{days<0?'逾期 '+(-days)+' 天':days===0?'今天':due.slice(0,10)}</time>
      <span>{title} {row.data.time} {clash && <b className="pl-late">时段重叠</b>}</span>
      <small>{row.data.person} {row.data.hours && row.data.hours+' 小时/周'}</small><ArrowUpRight size={15}/>
    </Link>
  })}</div>
}

// 首页和日程都从原记录派生，修改截止日时无需再同步一份副本。
export default function GrowthSummary({events}:{events?:EventItem[]}) {
  const schedule=!!events
  const [rows,setRows]=useState<GrowthRecord[]>([])
  const [result,setResult]=useState<any>()
  const [error,setError]=useState('')
  useEffect(()=>{
    let active=true
    listGrowth().then(async items=>{
      if(!active)return
      setRows(items)
      if(!schedule&&items.some(r=>['course','threshold','claim','rank'].includes(r.kind))){
        const r=await api('/api/study/calculate',{body:studyInput(items)})
        if(active)setResult(r.scenarios[0])
      }
    }).catch(e=>{if(active)setError(e.message)})
    return ()=>{active=false}
  },[schedule])
  const deadlines=agenda(rows)
  if(events)return <section className="pl-summary">
    {error?<p role="alert">{error}</p>:<Deadlines rows={rows} events={events}/>}
  </section>
  return <section className="pl-summary">
    <div className="pl-row"><Link to="/growth"><b>学期计划 →</b></Link>
      {result&&<Link to="/study">绩点 {result.metrics.绩点??'待补'}　综合分 {result.metrics.综合分??'待补'}　资格 {result.check.state}</Link>}
      {!result&&<Link to="/study">导入成绩与测算资格</Link>}
      <Link to="/schedule?tab=growth">成长待办 {deadlines.length} 项</Link></div>
    {error&&<p role="alert">{error}</p>}
  </section>
}

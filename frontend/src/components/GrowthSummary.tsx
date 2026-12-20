import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { listGrowth, GrowthRecord } from '../lib/growth'
import { agenda, studyInput } from '../lib/planning'
import { Deadlines } from '../pages/Growth'

// 首页和日程都从原记录派生，修改截止日时无需再同步一份副本。
export default function GrowthSummary({schedule=false}:{schedule?:boolean}) {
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
  if(schedule&&!deadlines.length&&!error)return null
  return <section className="pl-summary">
    <div className="pl-row"><Link to="/growth"><b>{schedule?'成长日程':'我的大学计划'} →</b></Link>
      {result&&<Link to="/study">绩点 {result.metrics.绩点??'待补'}　综合分 {result.metrics.综合分??'待补'}　资格 {result.check.state}</Link>}
      {!schedule&&!result&&<Link to="/study">导入成绩与测算资格</Link>}
      <Link to="/growth?tab=calendar">待办 {deadlines.length} 项</Link>
      <Link to="/growth?tab=coach">AI 规划</Link></div>
    {error&&<p role="alert">{error}</p>}
    {!!deadlines.length&&<Deadlines rows={rows} limit={schedule?6:2}/>}
  </section>
}

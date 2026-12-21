import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { BookmarkPlus, History, Plus, Send, Square } from 'lucide-react'
import GrowthCoach from '../components/GrowthCoach'
import { Compass, GraduationCap, Heart, BookOpen, Trophy, Microscope, Briefcase, MessagesSquare } from 'lucide-react'
import { api } from '../lib/api'
import { followTurn, stopTurn, type Turn } from '../lib/assistant'
import { Modal, useToast } from '../components/ui'
import MemorySettings from '../components/MemorySettings'
import McpSettings from '../components/McpSettings'
import ModelSettings from '../components/ModelSettings'
import type { AiLaunch } from '../components/AskAiButton'
import '../styles/assistants.css'

const examples:Record<string,string>={
  综合规划:'结合近期日程拆出三件本周优先完成的事。',
  保研定位:'结合专业排名和院校通知，按匹配条件给出申请优先级和原文依据。',
  心理支持:'等待结果的时候总忍不住刷新消息，想聊聊这种感受。',
  学业分析:'离目标绩点还差多少？下学期要达到什么水平？',
  竞赛规划:'按学校认定目录和当前进度，帮我筛选适合的赛道。',
  科研指导:'梳理手头课题、论文和返修的优先级，给出一周计划。',
  实践与履历:'根据参与过的活动，梳理适合放进简历的经历。',
  申请与面试:'核对每所院校的进度，按截止时间列出面试准备计划。'
}
const icons=[Compass,GraduationCap,Heart,BookOpen,Trophy,Microscope,Briefcase,MessagesSquare]
const colors=['#366ed1','#7352bb','#c94d73','#058476','#b36a12','#32809c','#996035','#5367b8']
const pages=['对话','长期记忆','模型设置','MCP 工具']
const status:Record<string,string>={running:'正在生成',cancelled:'已停止',failed:'生成中断',done:'完成'}
type Memo={title:string;content:string;source:string}
type Models={items:{id:string;name:string;model:string}[];selected:string}

export default function Assistants(){
  const loc=useLocation(), navigate=useNavigate(), toast=useToast()
  const [launch,setLaunch]=useState<AiLaunch|null>(loc.state)
  const [panel,setPanel]=useState('对话')
  const [roles,setRoles]=useState<Record<string,string[]>>({})
  const params=new URLSearchParams(loc.search)
  const requested=params.get('role')||''
  const [record,setRecord]=useState(params.get('select'))
  const [role,setRole]=useState(launch?(launch.context.page==='notices'?'保研定位':
    ['applications','materials'].includes(launch.context.page)?'申请与面试':'综合规划'):Object.keys(examples).includes(requested)?requested:'')
  const [history,setHistory]=useState<Turn[]>([])
  const [thread,setThread]=useState('')
  const [messages,setMessages]=useState<Turn[]>([])
  const [question,setQuestion]=useState(launch?.question||'')
  const [keyword,setKeyword]=useState('')
  const [models,setModels]=useState<Models>({items:[],selected:''})
  const [memo,setMemo]=useState<Memo>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [live,setLive]=useState('')
  const [pinned,setPinned]=useState(true)
  const log=useRef<HTMLDivElement>(null)
  const mounted=useRef(true)
  const generation=useRef(0)
  const last=messages[messages.length-1]
  const privateChat=role==='心理支持'
  const running=!!live
  function fail(e:Error){setError(e.message)}
  async function loadModels(){setModels(await api('/api/models'))}
  async function refresh(){
    const r=await api('/api/assistant')
    setHistory(r.items)
    setRoles(r.roles)
    return r
  }
  useEffect(()=>{
    mounted.current=true
    let active=true
    if(loc.state||loc.search)navigate(loc.pathname,{replace:true,state:null})
    Promise.all([refresh(),loadModels()]).then(([r])=>{
      if(!active)return
      const current=r.items.find((t:Turn)=>t.status==='running')
      if(current&&!launch&&!requested)void open(current)
      else if(launch?.autoStart&&!launch.context.material_id)send(launch.question)
    }).catch(fail)
    return ()=>{active=false;mounted.current=false;generation.current++}
  },[])
  useEffect(()=>{
    if(pinned&&log.current)log.current.scrollTop=log.current.scrollHeight
  },[messages,pinned,panel])
  async function run(fn:()=>Promise<void>){
    setBusy(true);setError('')
    try{await fn()}catch(e:any){fail(e)}finally{setBusy(false)}
  }
  function reset(next:string){
    generation.current++
    setMessages([]);setRole(next);setRecord(null)
    setLaunch(null);setThread('');setQuestion('');setKeyword('');setError('');setPinned(true)
  }
  async function follow(id:string){
    setLive(id)
    const seq=++generation.current
    const active=()=>mounted.current&&seq===generation.current
    try{
      await followTurn(id,t=>setMessages(prev=>prev.map(row=>row.id===id?{...row,...t}:row)),active)
      if(active())await refresh()
    }catch(e:any){if(active())fail(e)}
    finally{if(active())setLive('')}
  }
  function open(row:Turn){
    return run(async()=>{
      const r=await api('/api/assistant',{query:{thread:row.thread}})
      reset(row.role);setThread(row.thread);setMessages(r.items)
      const pending=r.items.find((t:Turn)=>t.status==='running')
      if(pending)void follow(pending.id)
    })
  }
  // 输入框和快捷问题走同一条发送路径。服务端按角色补充记忆和业务资料。
  function send(value=question){
    if(!value.trim()||busy||running)return
    run(async()=>{
      const started=await api('/api/assistant/runs',{body:{direct:true,role,thread,question:value,select:record,context:launch?.context}})
      setThread(started.thread);setPinned(true)
      setMessages(old=>[...old,{...started,question:value,role,trace:[],status:'running',answer:''}])
      setQuestion('');setLaunch(null);void follow(started.id)
    })
  }
  function remember(turn:Turn){
    setMemo({title:'私密心理摘要',content:'',
      source:'私密心理摘要'+' · '+turn.id})
  }
  return <div className="hub">
    <nav className="pl-tabs">{pages.map(p=><button key={p} aria-pressed={panel===p} disabled={(running||busy)&&p!=='对话'} onClick={()=>setPanel(p)}>{p==='对话'?'智能体':p}</button>)}
    </nav>
    {error&&<p role="alert">{error}</p>}
    {panel==='长期记忆'?<MemorySettings/>:panel==='模型设置'?<ModelSettings onChange={()=>loadModels().catch(fail)}/>:panel==='MCP 工具'?<McpSettings/>:
      <div className="hub-grid">
        <aside>{role&&<button className="btn" disabled={busy||running} onClick={()=>reset("")}>全部智能体</button>}{role&&<button className="btn soft" disabled={running||busy} onClick={()=>reset(role)}><Plus size={15}/>新对话</button>}
          <h3>最近对话</h3>
          {history.map(t=><button key={t.id} className="hub-history" aria-pressed={t.thread===thread} disabled={running||busy} onClick={()=>open(t)}>
            <small>{t.role} · {t.created_at.slice(5,16).replace('T',' ')}</small>
            <span>{t.role==='心理支持'?'私密对话':t.question}</span>{t.status==='running'&&'正在生成'}</button>)}
          {!history.length&&<p className="muted">发送第一条消息后，对话会保存在本机。</p>}
          <Link className="btn sm" to="/ai/records"><History size={15}/>早期定位记录</Link>
        </aside>
        {!role?<section className="hub-gallery">
          <header><h1>智能体广场</h1><input type="search" className="input" placeholder="搜索智能体或任务" aria-label="搜索智能体" value={keyword} onChange={e=>setKeyword(e.target.value)}/></header>
          <div className="hub-cards">{Object.keys(examples).map((name,i)=>{
            if(!roles[name]||!(name+examples[name]).includes(keyword.trim()))return null
            const Icon=icons[i]
            return <button key={name} disabled={busy} onClick={()=>reset(name)} className="hub-card">
              <Icon size={44} style={{color:colors[i],background:colors[i]+'12'}}/>
              <strong>{name}</strong><span>{examples[name]}</span>
            </button>
          })}</div>
          {!Object.keys(examples).some(name=>(name+examples[name]).includes(keyword.trim()))&&<p>没有匹配的智能体，试试“学业”或“竞赛”。</p>}
        </section>:<section className="hub-main">
          <div className="hub-controls"><strong>{role}</strong><small>{models.items.find(m=>m.id===models.selected)?.name||'默认模型'}</small></div>
          <div className="hub-log" ref={log} onScroll={e=>{const el=e.currentTarget;setPinned(el.scrollHeight-el.clientHeight-el.scrollTop<70)}}>
            {!messages.length&&<div className="hub-intro"><h2>{role}</h2>
              <p>{privateChat?'这里可以聊聊压力和感受。对话记录留在本机，消息发给所选模型，私密内容不自动写入共享记忆。这里提供日常支持，诊断和治疗请联系专业人员。':
                '发送时自动参考相关记忆和'}{!privateChat&&roles[role]?.join('、')}{record&&' · 已关联当前记录'}{launch?.context.material_id&&' · 发送将附带所选材料正文'}</p>
              <button className="btn soft" disabled={busy} onClick={()=>send(examples[role])}>{examples[role]}</button></div>}
            {messages.map(t=><article key={t.id}>
              <div className="hub-user">{t.question}</div>
              <small>{t.role}　{t.model}　{status[t.status]}</small>
              {!!t.trace?.length&&<details><summary>记忆与工具 · {t.trace.length}</summary>{t.trace.map((s,i)=><p key={i}>{s}</p>)}</details>}
              <div className="hub-answer">{t.answer}</div>
              {!privateChat&&t.status==='done'&&<GrowthCoach turn={t}/>}
              {t.error&&<p role="alert">{t.error}</p>}
              {t.status!=='running'&&<div className="pl-row">
                {privateChat&&!!t.answer&&<button className="btn sm" onClick={()=>remember(t)}><BookmarkPlus size={14}/>写一份可共享摘要</button>}
                <button className="btn sm" disabled={running} onClick={()=>setQuestion(t.question)}>重新提问</button></div>}
            </article>)}
          </div>
          {!pinned&&<button className="btn sm" onClick={()=>setPinned(true)}>回到最新</button>}
          {last?.pending&&<div className="hub-pending"><b>外部工具请求 · {last.pending.server} / {last.pending.tool}</b>
            <p>{last.pending.url}</p><pre>{JSON.stringify(last.pending.arguments,null,2)}</pre>
            <p>允许后会向该服务发送以上参数，结果将返回当前模型。拒绝或超时后跳过本次调用。</p>
            {[true,false].map(v=><button className="btn" key={String(v)} onClick={()=>api('/api/assistant/runs/'+live,{body:{ticket:last.pending?.ticket,approved:v}}).catch(fail)}>{v?'仅允许这次':'拒绝'}</button>)}</div>}
          <div className="hub-compose">
            <textarea aria-label="对话问题" rows={3} placeholder="输入问题，Enter 发送，Shift + Enter 换行" value={question} onChange={e=>setQuestion(e.target.value)}
              onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing&&!running&&!busy&&question.trim()){e.preventDefault();send()}}}/>
            <div className="pl-row"><small>{running?'生成中，停止后会保留已收到的文字。':busy?'正在处理…':'Enter 发送 · Shift + Enter 换行'}</small>
              {running?<button className="btn danger" onClick={()=>stopTurn(live).catch(fail)}><Square size={14}/>停止生成</button>:
                <button className="btn primary" onClick={()=>send()} disabled={busy||!question.trim()}><Send size={14}/>发送</button>}</div>
          </div>
        </section>}
      </div>}
    <Modal open={!!memo} title="核对长期记忆" onClose={()=>setMemo(undefined)}>
      {memo&&<><p>{privateChat?'只写愿意长期保留的摘要，默认停用，需到长期记忆里单独启用。':'保存前请删去隐私信息。启用后，其他智能体也能引用。'}</p>
        <input className="input" aria-label="记忆标题" maxLength={100} value={memo.title} onChange={e=>setMemo({...memo,title:e.target.value})}/>
        <textarea rows={7} className="textarea" aria-label="记忆摘要" maxLength={2000} value={memo.content} onChange={e=>setMemo({...memo,content:e.target.value})}/>
        {error&&<p role="alert">{error}</p>}<button className="btn primary" disabled={busy||!memo.title.trim()||!memo.content.trim()} onClick={()=>run(async()=>{
          await api('/api/memory',{body:{...memo,confirmed:true}});setMemo(undefined);toast.push('记忆已保存','ok')
        })}>确认保存</button></>}
    </Modal>
  </div>
}

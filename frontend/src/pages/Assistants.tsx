import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { BookmarkPlus, History, Plus, Send, Square } from 'lucide-react'
import GrowthCoach from '../components/GrowthCoach'
import { Compass, GraduationCap, Heart, BookOpen, Trophy, Microscope, Briefcase, MessagesSquare } from 'lucide-react'
import { api } from '../lib/api'
import { enqueueTurn, followTurn, inProgress, stopTurn, type Turn } from '../lib/assistant'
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
const status:Record<string,string>={running:'正在生成',stopping:'正在停止',cancelled:'已停止',failed:'生成中断',done:'完成'}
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
  const [stopRequested,setStopRequested]=useState('')
  const [pinned,setPinned]=useState(true)
  const log=useRef<HTMLDivElement>(null)
  const mounted=useRef(true)
  const generation=useRef(0)
  const last=messages[messages.length-1]
  const privateChat=role==='心理支持'
  const running=!!live
  const stopping=running&&(stopRequested===live||last?.status==='stopping')
  const queued=last?.queued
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
      const current=r.items.find(inProgress)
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
      // 后续消息会创建新一轮。取回整个会话以补齐问题、模型和在后台完成的轮次。
      while(active()){
        const finished=await followTurn(id,t=>setMessages(prev=>prev.map(row=>row.id===t.id?{...row,...t}:row)),active)
        if(!active()||!finished.next_id)break
        const {items}=await api<{items:Turn[]}>('/api/assistant',{query:{thread:finished.thread}})
        if(!active())return
        setMessages(items)
        const pending=items.find(inProgress)
        if(!pending)break
        id=pending.id
        setLive(id)
      }
      if(active())await refresh()
    }catch(e:any){if(active())fail(e)}
    finally{if(active())setLive('')}
  }
  function open(row:Turn){
    return run(async()=>{
      const r=await api('/api/assistant',{query:{thread:row.thread}})
      reset(row.role);setThread(row.thread);setMessages(r.items)
      const pending=r.items.find(inProgress)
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
  function enqueue(mode:'steer'|'followup'){
    if(!running||busy||stopping||!question.trim())return
    const value=question
    run(async()=>{
      await enqueueTurn(live,mode,value)
      setQuestion(current=>current===value?'':current)
      setPinned(true)
    })
  }
  async function stop(){
    setStopRequested(live)
    try{await stopTurn(live)}
    catch(e:any){setStopRequested('');fail(e)}
  }
  function remember(turn:Turn){
    setMemo({title:'私密心理摘要',content:'',
      source:'私密心理摘要'+' · '+turn.id})
  }
  return <div className="hub">
    <nav className="pl-tabs">{pages.map(p=><button key={p} aria-pressed={panel===p} disabled={(running||busy)&&p!=='对话'} onClick={()=>setPanel(p)}>{p==='对话'?'智能体':p}</button>)}
    </nav>
    {error&&<p role="alert">{error}</p>}
    {panel==='长期记忆'?<MemorySettings openSource={(thread,id)=>run(async()=>{
      const {items}=await api<{items:Turn[]}>('/api/assistant',{query:{thread}})
      const source=items.find(t=>t.id===id)
      if(!source)throw new Error('原对话已找不到了')
      reset(source.role);setPanel('对话');setThread(thread);setMessages(items);setPinned(false)
      requestAnimationFrame(()=>document.getElementById('turn-'+id)?.scrollIntoView({block:'center'}))
    })}/>:panel==='模型设置'?<ModelSettings onChange={()=>loadModels().catch(fail)}/>:panel==='MCP 工具'?<McpSettings/>:
      <div className="hub-grid">
        <aside>{role&&<button className="btn" disabled={busy||running} onClick={()=>reset("")}>全部智能体</button>}{role&&<button className="btn soft" disabled={running||busy} onClick={()=>reset(role)}><Plus size={15}/>新对话</button>}
          <h3>最近对话</h3>
          {history.map(t=><button key={t.id} className="hub-history" aria-pressed={t.thread===thread} disabled={running||busy} onClick={()=>open(t)}>
            <small>{t.role} · {t.created_at.slice(5,16).replace('T',' ')}</small>
            <span>{t.role==='心理支持'?'私密对话':t.question}</span>{inProgress(t)&&status[t.status]}</button>)}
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
            {messages.map(t=><article key={t.id} id={'turn-'+t.id}>
              <div className="hub-user">{t.question}</div>
              <small>{t.role}　{t.model}　{status[t.status]}</small>
              {!!t.trace?.length&&<details><summary>记忆与工具 · {t.trace.length}</summary>{t.trace.map((s,i)=><p key={i}>{s}</p>)}</details>}
              {t.steered?.map((value,i)=><div key={i} className="hub-user"><small>已插话　</small>{value}</div>)}
              {t.trace?.filter(line=>/ · (未提交|已发出，结果未知)$/.test(line)).map((line,i)=><p key={i} role="status">{line}</p>)}
              {!inProgress(t)&&t.queued&&[...t.queued.steer,...t.queued.followup].map((text,i)=>
                <p key={i}>未发送　{text}</p>)}
              <div className="hub-answer">{t.answer}</div>
              {!privateChat&&t.status==='done'&&<GrowthCoach turn={t}/>}
              {t.error&&<p role="alert">{t.error}</p>}
              {!inProgress(t)&&<div className="pl-row">
                {privateChat&&!!t.answer&&<button className="btn sm" onClick={()=>remember(t)}><BookmarkPlus size={14}/>写一份可共享摘要</button>}
                <button className="btn sm" disabled={running} onClick={()=>setQuestion(t.question)}>重新提问</button></div>}
            </article>)}
          </div>
          {!pinned&&<button className="btn sm" onClick={()=>setPinned(true)}>回到最新</button>}
          {running&&!stopping&&last?.pending&&<div className="hub-pending"><b>外部工具请求 · {last.pending.server} / {last.pending.tool}</b>
            <p>{last.pending.url}</p><pre>{JSON.stringify(last.pending.arguments,null,2)}</pre>
            <p>允许后会向该服务发送以上参数，结果将返回当前模型。拒绝或超时后跳过本次调用。</p>
            {[true,false].map(v=><button className="btn" key={String(v)} disabled={busy} onClick={()=>run(()=>api('/api/assistant/runs/'+live,{body:{ticket:last.pending?.ticket,approved:v}}))}>{v?'仅允许这次':'拒绝'}</button>)}</div>}
          {running&&queued&&!!(queued.steer.length+queued.followup.length)&&<div className="hub-queue" aria-live="polite">
            {queued.steer.map((value,i)=><p key={'s'+i}><b>待插话</b>{value}</p>)}
            {queued.followup.map((value,i)=><p key={'f'+i}><b>稍后发送</b>{value}</p>)}
            <small>停止生成会清空待发送的消息。</small>
          </div>}
          <div className="hub-compose">
            <textarea aria-label="对话问题" rows={3} placeholder={running?'补充本轮要求，或排到下一轮':'输入问题，Enter 发送，Shift + Enter 换行'} value={question} onChange={e=>setQuestion(e.target.value)}
              onKeyDown={e=>{
                if(e.key!=='Enter'||e.shiftKey||e.nativeEvent.isComposing)return
                e.preventDefault()
                if(running)enqueue('steer')
                else send()
              }}/>
            <div className="hub-actions">
              <small>{stopping?'正在停止，已生成的文字会保留。':running?'Enter 插话 · 稍后发送会另起一轮':busy?'正在处理…':'Enter 发送 · Shift + Enter 换行'}</small>
              {running?<><button className="btn danger" disabled={stopping} onClick={stop}><Square size={14}/>{stopping?'正在停止':'停止生成'}</button>
                {!stopping&&<><button className="btn" onClick={()=>enqueue('followup')} disabled={busy||!question.trim()}>稍后发送</button>
                  <button className="btn primary" onClick={()=>enqueue('steer')} disabled={busy||!question.trim()}>插话</button></>}</>:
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

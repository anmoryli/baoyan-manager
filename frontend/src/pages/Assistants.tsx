import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { BookmarkPlus, History, Plus, Send, Square } from 'lucide-react'
import { api } from '../lib/api'
import { followTurn, stopTurn, type Preview, type Turn } from '../lib/assistant'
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
const pages=['对话','长期记忆','模型设置','MCP 工具']
const status:Record<string,string>={running:'正在生成',cancelled:'已停止',failed:'生成中断',done:'完成'}
type Memo={title:string;content:string;source:string}
type Models={items:{id:string;name:string;model:string}[];selected:string}

export default function Assistants(){
  const loc=useLocation(), navigate=useNavigate(), toast=useToast()
  const [launch,setLaunch]=useState<AiLaunch|null>(loc.state)
  const [panel,setPanel]=useState('对话')
  const [roles,setRoles]=useState<Record<string,string[]>>({})
  const [role,setRole]=useState('综合规划')
  const [history,setHistory]=useState<Turn[]>([])
  const [thread,setThread]=useState('')
  const [messages,setMessages]=useState<Turn[]>([])
  const [question,setQuestion]=useState(launch?.question||'')
  const [keyword,setKeyword]=useState('')
  const [tools,setTools]=useState<string[]>([])
  const [memory,setMemory]=useState(true)
  const [mcp,setMcp]=useState(false)
  const [models,setModels]=useState<Models>({items:[],selected:''})
  const [preview,setPreview]=useState<Preview>()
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
    if(loc.state)navigate(loc.pathname,{replace:true,state:null})
    Promise.all([refresh(),loadModels()]).then(([r])=>{
      if(!active)return
      const initial=launch?.context.page==='notices'?'保研定位':
        ['applications','materials'].includes(launch?.context.page||'')?'申请与面试':'综合规划'
      setRole(initial);setTools(r.roles[initial])
      const current=r.items.find((t:Turn)=>t.status==='running')
      if(current&&!launch)void open(current,r.roles)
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
    setMessages([]);setRole(next);setTools(roles[next]||[]);setMemory(next!=='心理支持')
    setLaunch(null);setMcp(false);setThread('');setQuestion('');setKeyword('');setError('');setPreview(undefined);setPinned(true)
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
  function open(row:Turn,map=roles){
    return run(async()=>{
      const r=await api('/api/assistant',{query:{thread:row.thread}})
      reset(row.role);setThread(row.thread);setMessages(r.items);setTools(map[row.role]||[])
      const pending=r.items.find((t:Turn)=>t.status==='running')
      if(pending)void follow(pending.id)
    })
  }
  function prepare(){
    run(async()=>{
      const r=await api('/api/assistant/preview',{body:{role,thread,question,memory,tools,mcp,keyword,profile:models.selected,context:launch?.context}})
      setPreview(r.preview)
    })
  }
  function send(){
    if(!preview)return
    run(async()=>{
      const started=await api('/api/assistant/runs',{body:{...preview,consent:true}})
      setThread(started.thread);setPinned(true);setMessages(old=>[...old,{...started,question,role,model:preview.model,trace:preview.sources,status:'running',answer:''}])
      setQuestion('');setLaunch(null);setPreview(undefined);void follow(started.id)
    })
  }
  function remember(turn:Turn){
    setMemo({title:privateChat?'私密心理摘要':turn.question.slice(0,60),content:privateChat?'':turn.answer.slice(0,2000),
      source:(privateChat?'私密心理摘要':turn.role)+' · '+turn.id})
  }
  const selected=history.find(t=>t.status==='running')
  return <div className="main-inner hub">
    <header className="page-head"><div className="grow"><h1>智能体工作台</h1></div>
      <Link className="btn" to="/ai/records"><History size={15}/>原有问答与定位</Link>
      <Link className="btn" to="/growth?tab=coach">选取成长资料</Link>
    </header>
    <nav className="pl-tabs">{pages.map(p=><button key={p} aria-pressed={panel===p} onClick={()=>setPanel(p)}>{p}</button>)}
      {running&&<button className="hub-stop" onClick={()=>stopTurn(live).catch(fail)}><Square size={13}/>停止</button>}
    </nav>
    {error&&<p role="alert">{error}</p>}
    {panel==='长期记忆'?<MemorySettings/>:panel==='模型设置'?<ModelSettings onChange={()=>loadModels().catch(fail)}/>:panel==='MCP 工具'?<McpSettings/>:
      <div className="hub-grid">
        <aside><button className="btn soft" disabled={running||busy} onClick={()=>reset(role)}><Plus size={15}/>新对话</button>
          <h3>最近对话</h3>
          {history.map(t=><button key={t.id} className="hub-history" aria-pressed={t.thread===thread} disabled={running||busy} onClick={()=>open(t)}>
            <small>{t.role} · {t.created_at.slice(5,16).replace('T',' ')}</small>
            <span>{t.role==='心理支持'?'私密对话':t.question}</span>{t.status==='running'&&'正在生成'}</button>)}
          {!history.length&&<p className="muted">发送第一条消息后，对话会保存在本机。</p>}
        </aside>
        <section className="hub-main">
          <div className="hub-controls"><select className="select" aria-label="智能体" disabled={running||busy} value={role} onChange={e=>reset(e.target.value)}>
            {Object.keys(roles).map(k=><option key={k}>{k}</option>)}{role==='成长助手'&&<option>成长助手</option>}</select>
            <select aria-label="本次模型" className="select" disabled={running||busy} value={models.selected} onChange={e=>setModels({...models,selected:e.target.value})}>
              {models.items.map(m=><option key={m.id} value={m.id}>{m.name} · {m.model}</option>)}</select></div>
          {selected&&!running&&selected.thread!==thread&&<button className="btn" onClick={()=>open(selected)}>返回正在生成的对话</button>}
          <div className="hub-log" ref={log} onScroll={e=>{const el=e.currentTarget;setPinned(el.scrollHeight-el.clientHeight-el.scrollTop<70)}}>
            {!messages.length&&<div className="hub-intro"><h2>{role}</h2>
              <p>{privateChat?'这里可以聊聊压力和感受。对话记录留在本机，只有你确认的文字会发送给所选模型。这里提供日常支持，诊断和治疗请联系专业人员。':
                '同一账号下的智能体可引用你启用的记忆。每次发送前都可以查看和删改引用内容。'}</p>
              <button className="btn soft" onClick={()=>setQuestion(examples[role]||'')}>{examples[role]}</button></div>}
            {messages.map(t=><article key={t.id}>
              <div className="hub-user">{t.question}</div>
              <small>{t.role}　{t.model}　{status[t.status]}</small>
              {!!t.trace?.length&&<details><summary>记忆与工具 · {t.trace.length}</summary>{t.trace.map((s,i)=><p key={i}>{s}</p>)}</details>}
              <div className="hub-answer">{t.answer}</div>
              {t.error&&<p role="alert">{t.error}</p>}
              {t.status!=='running'&&<div className="pl-row">
                {!!t.answer&&<button className="btn sm" onClick={()=>remember(t)}><BookmarkPlus size={14}/>{privateChat?'写一份可共享摘要':'提取为长期记忆'}</button>}
                <button className="btn sm" disabled={running} onClick={()=>setQuestion(t.question)}>重新提问</button></div>}
            </article>)}
          </div>
          {!pinned&&<button className="btn sm" onClick={()=>setPinned(true)}>回到最新</button>}
          {last?.pending&&<div className="hub-pending"><b>外部工具请求 · {last.pending.server} / {last.pending.tool}</b>
            <p>{last.pending.url}</p><pre>{JSON.stringify(last.pending.arguments,null,2)}</pre>
            <p>允许后会向该服务发送以上参数，结果将返回当前模型。拒绝或超时后跳过本次调用。</p>
            {[true,false].map(v=><button className="btn" key={String(v)} onClick={()=>api('/api/assistant/runs/'+live,{body:{ticket:last.pending?.ticket,approved:v}}).catch(fail)}>{v?'仅允许这次':'拒绝'}</button>)}</div>}
          <div className="hub-compose">
            <div className="hub-options">
              <label><input type="checkbox" checked={memory} onChange={e=>setMemory(e.target.checked)}/>长期记忆</label>
              {(roles[role]||[]).map((k:string)=><label key={k}><input type="checkbox" checked={tools.includes(k)} onChange={e=>setTools(e.target.checked?[...tools,k]:tools.filter(x=>x!==k))}/>{k}</label>)}
              {!privateChat&&role!=='成长助手'&&<label><input type="checkbox" checked={mcp} onChange={e=>setMcp(e.target.checked)}/>MCP 工具</label>}
              {['保研定位','竞赛规划'].includes(role)&&<input className="input sm" placeholder={role==='保研定位'?'院校关键词':'竞赛关键词'} value={keyword} onChange={e=>setKeyword(e.target.value)}/>}
            </div>
            <textarea aria-label="对话问题" rows={3} placeholder="输入问题，Enter 预览，Shift + Enter 换行" value={question} onChange={e=>setQuestion(e.target.value)}
              onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing&&!running&&!busy&&question.trim()){e.preventDefault();prepare()}}}/>
            <div className="pl-row"><small>{running?'生成中，停止后会保留已收到的文字。':busy?'正在处理…':'发送之前可以删减资料'}</small>
              {running?<button className="btn danger" onClick={()=>stopTurn(live).catch(fail)}><Square size={14}/>停止生成</button>:
                <button className="btn primary" onClick={prepare} disabled={busy||!question.trim()}><Send size={14}/>预览并发送</button>}</div>
          </div>
        </section>
      </div>}
    <Modal wide open={!!preview} title="核对发送内容" onClose={()=>setPreview(undefined)}>
      {preview&&<><p>{preview.model} · {preview.destination}</p>
        <p>{preview.sources.join('、')||'未附加记忆或本地工具结果'}　{preview.tool_names.length>0&&('可申请调用 '+preview.tool_names.length+' 项外部工具')}</p>
        <textarea className="textarea" aria-label="本次提供给模型的资料" rows={12} value={preview.text} onChange={e=>setPreview({...preview,text:e.target.value})}/>
        {error&&<p role="alert">{error}</p>}
        <div className="pl-row"><button className="btn" onClick={()=>setPreview(undefined)}>取消</button>
          <button className="btn primary" disabled={busy||!preview.text.trim()} onClick={send}>确认发送</button></div></>}
    </Modal>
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

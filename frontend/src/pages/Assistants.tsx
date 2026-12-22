import AssistantWorkflow, {MaterialPicker,bundleExample} from '../components/AssistantWorkflow'
import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { BookmarkPlus, History, Plus, ArrowUp, Square, ListChecks, CalendarDays, FilePenLine, ArrowUpRight, MessageSquare } from 'lucide-react'
import { ResizeHandle } from '../components/ResizeHandle'
import { historyStamp, renderAnswer } from './AiAdvisor'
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
    ['applications','materials'].includes(launch.context.page)?'申请与面试':'综合规划'):Object.keys(examples).includes(requested)?requested:'综合规划')
  const [history,setHistory]=useState<Turn[]>([])
  const [thread,setThread]=useState('')
  const [messages,setMessages]=useState<Turn[]>([])
  const [question,setQuestion]=useState(launch?.question||'')
  const [files,setFiles]=useState<File[]>([])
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
    setFiles([]);setLaunch(null);setThread('');setQuestion('');setKeyword('');setError('');setPinned(true)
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
  function send(value=question,selectedRole=role){
    if(!value.trim()||busy||running)return
    run(async()=>{
      const data={direct:true,role:selectedRole,thread,question:value,select:record,context:launch?.context}
      const form=new FormData()
      if(files.length){
        form.append('data',JSON.stringify(data))
        files.forEach(f=>form.append('files',f,f.name))
      }
      const started=await api('/api/assistant/runs',{body:files.length?form:data})
      setFiles([])
      setRole(selectedRole);setThread(started.thread);setPinned(true)
      setMessages(old=>[...old,{...started,question:value,role:selectedRole,trace:[],status:'running',answer:''}])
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
  const stamps=history.map(t=>historyStamp(t.created_at,new Date()))
  return <div className={panel==='对话'?'main-inner wide advisor':'hub'}>
    <div className="page-head"><div className="grow"><h1>AI 助手</h1>
      <div className="small muted">{role||'智能体广场'} · {models.items.find(m=>m.id===models.selected)?.name||'默认模型'}</div>
    </div>
    <nav className="pl-tabs">{pages.map(p=><button key={p} aria-pressed={panel===p} disabled={(running||busy)&&p!=='对话'} onClick={()=>setPanel(p)}>{p}</button>)}
    </nav></div>
    {error&&<p role="alert">{error}</p>}
    {panel==='长期记忆'?<MemorySettings openSource={(thread,id)=>run(async()=>{
      const {items}=await api<{items:Turn[]}>('/api/assistant',{query:{thread}})
      const source=items.find(t=>t.id===id)
      if(!source)throw new Error('原对话已找不到了')
      reset(source.role);setPanel('对话');setThread(thread);setMessages(items);setPinned(false)
      requestAnimationFrame(()=>document.getElementById('turn-'+id)?.scrollIntoView({block:'center'}))
    })}/>:panel==='模型设置'?<ModelSettings onChange={()=>loadModels().catch(fail)}/>:panel==='MCP 工具'?<McpSettings/>:
      <div className="advisor-body resizable-grid">
        <ResizeHandle pane="conversations"/>
        <aside className="advisor-history" aria-label="会话记录">
          <div className="history-head">
            <button className="new-session" disabled={busy||running} onClick={()=>reset('综合规划')}><Plus size={18}/>新建会话</button>
          </div>
          <div className="history-scroll">
            {!history.length&&<div className="history-empty"><History size={23}/><strong>还没有会话</strong><span>提问后可以在这里继续查看。</span></div>}
            {history.map((t,i)=><div key={t.id}>
              {stamps[i].group!==stamps[i-1]?.group&&<h3>{stamps[i].group}</h3>}
              <button className="session-row" disabled={running||busy} aria-current={t.thread===thread||undefined} onClick={()=>open(t)}>
                <span className="session-symbol"><MessageSquare size={15}/></span>
                <span className="session-text"><span className="session-title">{t.role==='心理支持'?'私密对话':t.question}</span>
                  <span className="session-meta">{t.role}{inProgress(t)&&status[t.status]}<time>{stamps[i].time}</time></span>
                </span>
              </button>
            </div>)}
          </div>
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
        </section>:<section className="advisor-thread">
          <div className="advisor-messages" ref={log} onScroll={e=>{const el=e.currentTarget;setPinned(el.scrollHeight-el.clientHeight-el.scrollTop<70)}}>
            {!messages.length&&<div className="advisor-start"><div className="flight-mark" aria-hidden="true">
                  <svg viewBox="0 0 188 66" fill="none">
                    <path d="M3 48Q20 15 45 33C68 53 25 54 39 32S85 17 102 36" stroke="#8199ce" strokeDasharray="3 4" strokeLinecap="round" />
                    <path fill="#eab47e" d="m139 13 2 6 6 2-6 2-2 6-2-6-6-2 6-2z" />
                    <circle cx="161" cy="39" r="3" fill="#b6c8ee" />
                  </svg>
                  <i className="advisor-emblem" />
                </div>
                <h2>{role==='综合规划'?'今天想先解决哪件事？':role}</h2>
              <p>{privateChat?'这里可以聊聊压力和感受。对话记录留在本机，消息发给所选模型，私密内容不自动写入共享记忆。这里提供日常支持，诊断和治疗请联系专业人员。':
                '发送时自动参考相关记忆和'}{!privateChat&&roles[role]?.join('、')}{record&&' · 已关联当前记录'}{launch?.context.material_id&&' · 发送将附带所选材料正文'}</p>
              {role==='综合规划'&&!launch&&!record?<div className="advisor-prompts">
                  {[
                    { title: '院校定位', question: '根据我的档案做一次院校定位', icon: GraduationCap },
                    { title: '申请进度', question: '汇总我的申请进度和缺失材料', icon: ListChecks },
                    { title: '日程安排', question: '根据任务和日程安排今天该做什么', icon: CalendarDays },
                    { title: '个人陈述', question: '帮我梳理个人陈述的写作提纲', icon: FilePenLine },
                  ].map(({ title, question, icon: Icon }) => (
                    <button key={title} className="btn" onClick={() => send(question,title==='院校定位'?'保研定位':'综合规划')} disabled={busy||!!files.length}>
                      <Icon size={20} /><strong>{title}</strong><ArrowUpRight size={16} />
                      <span>{question}</span>
                    </button>
                  ))}
                </div>:
                <button className="btn soft" disabled={busy||!!files.length} onClick={()=>send(launch?.question||examples[role])}>{launch?.question||examples[role]}</button>}
            </div>}
            {messages.map(t=><article className="chat" key={t.id} id={'turn-'+t.id}>
              <div className="bubble user">{t.question}</div>
              <div className="answer-sign"><i className="advisor-emblem"/>AI 助手 · {t.role} {inProgress(t)||t.status==="cancelled"?status[t.status]:""}</div>
              {!!t.trace?.length&&<details><summary>记忆与工具 · {t.trace.length}</summary>{t.trace.map((s,i)=><p key={i}>{s}</p>)}</details>}
              {t.steered?.map((value,i)=><div key={i} className="bubble user"><small>已插话　</small>{value}</div>)}
              {t.trace?.filter(line=>/ · (未提交|已发出，结果未知)$/.test(line)).map((line,i)=><p key={i} role="status">{line}</p>)}
              {!inProgress(t)&&t.queued&&[...t.queued.steer,...t.queued.followup].map((text,i)=>
                <p key={i}>未发送　{text}</p>)}
              <div className={inProgress(t)?"bubble ai streaming":"bubble ai"}>{t.answer?renderAnswer(t.answer):inProgress(t)?(t.workflow && t.trace[t.trace.length-1] || "正在思考…"):null}</div>
              {t.workflow&&<AssistantWorkflow turn={t} send={s=>send(s)} disabled={busy||running||!!files.length||t!==last}/>}
              {!t.workflow&&!privateChat&&t.status==='done'&&<GrowthCoach turn={t}/>}
              {t.error&&<p role="alert">{t.error}</p>}
              {!inProgress(t)&&<div className="pl-row">
                {privateChat&&!!t.answer&&<button className="btn sm" onClick={()=>remember(t)}><BookmarkPlus size={14}/>写一份可共享摘要</button>}
                <button className="btn sm" disabled={running} onClick={()=>setQuestion(t.question)}>重新提问</button></div>}
            </article>)}
          </div>
          <div className="advisor-dock">
          {!pinned&&<button className="btn sm soft back-latest" onClick={()=>setPinned(true)}>回到最新</button>}
          {running&&!stopping&&last?.pending&&<div className="hub-pending"><b>{last.pending.server==='本机'?'本机工具请求':'外部工具请求'} · {last.pending.server} / {last.pending.tool}</b>
            {last.pending.url&&<p>{last.pending.url}</p>}<pre>{JSON.stringify(last.pending.arguments,null,2)}</pre>
            <p>{last.pending.server==='本机'?'允许后在本机执行以上操作，结果将返回当前模型。拒绝或超时后跳过本次调用。':'允许后会向该服务发送以上参数，结果将返回当前模型。拒绝或超时后跳过本次调用。'}</p>
            {[true,false].map(v=><button className="btn" key={String(v)} disabled={busy} onClick={()=>run(()=>api('/api/assistant/runs/'+live,{body:{ticket:last.pending?.ticket,approved:v}}))}>{v?'仅允许这次':'拒绝'}</button>)}</div>}
          {running&&queued&&!!(queued.steer.length+queued.followup.length)&&<div className="hub-queue" aria-live="polite">
            {queued.steer.map((value,i)=><p key={'s'+i}><b>待插话</b>{value}</p>)}
            {queued.followup.map((value,i)=><p key={'f'+i}><b>稍后发送</b>{value}</p>)}
            <small>停止后，未发送的消息留在原对话。</small>
          </div>}
          {!running&&role==='综合规划'&&!messages.length&&!launch&&!record&&!files.length&&<div className="assistant-examples">
            <button disabled={busy} onClick={()=>setQuestion(bundleExample)}>整理申请材料</button>
            <button disabled={busy} onClick={()=>setQuestion('我刚上大一，按本校学院推免政策该准备什么？')}>查询本校推免政策</button>
          </div>}
          <div className="composer">
            <textarea aria-label="对话问题" rows={1} placeholder={running?(last?.workflow?'排到下一轮':'补充本轮要求，或排到下一轮'):'输入问题，Enter 发送，Shift + Enter 换行'} value={question} onChange={e=>setQuestion(e.target.value)}
              onKeyDown={e=>{
                if(e.key!=='Enter'||e.shiftKey||e.nativeEvent.isComposing)return
                e.preventDefault()
                if(running)enqueue(last?.workflow?'followup':'steer')
                else send()
              }}/>
            <div className="composer-actions">
              {!running&&['综合规划','申请与面试'].includes(role)&&<MaterialPicker files={files} disabled={busy} onChange={next=>{
                setFiles(next);if(next.length&&!question.trim())setQuestion('帮我整理申请材料并合并成 PDF')
              }}/>}
              {!running&&<button className="btn ghost" disabled={busy} onClick={()=>reset('')}><Compass size={15}/>切换智能体</button>}
              {running?<><button className="btn danger" disabled={stopping} onClick={stop}><Square size={14}/>{stopping?'正在停止':'停止生成'}</button>
                {!stopping&&<><button className="btn" onClick={()=>enqueue('followup')} disabled={busy||!question.trim()}>稍后发送</button>
                  {!last?.workflow&&<button className="btn primary" onClick={()=>enqueue('steer')} disabled={busy||!question.trim()}>插话</button>}</>}</>:
                <button className="btn primary" onClick={()=>send()} disabled={busy||!question.trim()}><ArrowUp size={16}/>发送</button>}</div>
          </div>
          <div className="small dim advisor-note">{running?(last?.workflow?'Enter 排到下一轮':'Enter 插话 · 稍后发送会另起一轮'):files.length?'已选材料仅本次在本机使用，发送前可点已选清单修改。':'材料整理、政策核验、院校定位在本机处理，普通聊天发给当前模型。'}</div>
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

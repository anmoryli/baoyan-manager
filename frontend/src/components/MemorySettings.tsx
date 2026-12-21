import { useCallback, useEffect, useRef, useState } from 'react'
import { Pin, Plus, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { useToast } from './ui'
import '../styles/memory.css'

const labels={active:'当前',conflicted:'待确认',archived:'已归档',superseded:'历史版本',all:'全部'}
type Status=keyof typeof labels
type Memory = {
  versionId:number
  status:Exclude<Status,'all'>
  parentId?:number
  validFrom:string
  validTo?:string
  supersededBy?:number
  accessCount:number
  lastAccess?:string
  thread?:string
  turnId?:string
  quote?:string
  id: number
  title: string
  content: string
  source: string
  pinned: boolean
  enabled: boolean
  sensitive: boolean
  updated_at: string
  revision: number
}
type Draft = { original?:Memory, title:string, content:string, private:boolean }
type Action = { item: Memory, operation:'remove'|'enable' }

// 内容变更、授权引用和删除都在当前区域复核，避免在设置窗口里再叠一层弹窗。
export default function MemorySettings({openSource}:{openSource:(thread:string,id:string)=>void}) {
  const [filter,setFilter]=useState<Status>('active')
  const [date,setDate]=useState('')
  const [asOf,setAsOf]=useState('')
  const editor=useRef<HTMLDivElement>(null)
  const [items,setItems] = useState<Memory[]>([])
  const [query,setQuery] = useState('')
  const [draft,setDraft] = useState<Draft>()
  const [action,setAction] = useState<Action>()
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const [loading,setLoading] = useState(true)
  const [refresh,setRefresh] = useState(0)
  const toast=useToast()

  useEffect(()=>{if(action||draft)editor.current?.scrollIntoView({block:'nearest'})},[!!action,!!draft])
  const reload=useCallback(()=>setRefresh(n=>n+1),[])
  useEffect(()=>{
    let active=true
    setLoading(true)
    api<{items:Memory[]}>('/api/memory',{query:{status:'all',asOf:asOf||undefined}})
      .then(res=>{if(active){setItems(res.items);setError('')}})
      .catch(err=>{if(active)setError(err.message)})
      .finally(()=>{if(active)setLoading(false)})
    return ()=>{ active=false }
  },[refresh,asOf])

  // 搜索词留在本机界面里，避免把私密检索内容拼到请求地址里。
  const norm=(s:string)=>s.normalize('NFKC').toLowerCase()
  const matches=items.filter(item=>[item.title,item.content,item.source,item.quote||''].some(s=>norm(s).includes(norm(query.trim()))))
  const subset=(status:Status)=>matches.filter(item=>status==='all'||item.status===status)
  const visible=subset(filter)
  function at(time:string){
    setItems([]);setLoading(true);setAsOf(time);setFilter(time?'all':'active')
    if(!time)setDate('')
  }
  async function apply(item:Memory|undefined, changes:Record<string,unknown>, remove=false) {
    if(busy) return
    setBusy(true)
    setError('')
    try {
      const res=await api<{item?:Memory}>(item?'/api/memory/'+item.id:'/api/memory',{
        method:remove?'DELETE':item?'PATCH':'POST',
        body:{revision:item?.revision,...changes}
      })
      if(res.item?.sensitive && !res.item.enabled && changes.content) toast.push('已保存为私密记忆。启用后 AI 才能引用。','ok')
      else toast.push(remove?'记忆已删除':'已保存','ok')
      setDraft(undefined)
      setAction(undefined)
      if(changes.content){setQuery('');setFilter(res.item?.status||'active')}
      reload()
    } catch(err:any) {setError(err.message)}
    finally {setBusy(false)}
  }
  function save() {
    if(!draft) return
    const source=draft.private?'手动添加 · 私密':'手动添加'
    apply(draft.original,{title:draft.title,content:draft.content,confirmed:true,...(draft.original?{}:{source})})
  }
  const locked=busy||loading||!!draft||!!action
  return <section className="memory-settings" aria-label="长期记忆管理">
    <div className="memory-line">
      <h3>长期记忆</h3>
      <button type="button" className="btn sm" disabled={locked} onClick={reload}>刷新</button>
      <button type="button" className="btn primary sm" disabled={locked||!!asOf}
        onClick={()=>setDraft({title:'',content:'',private:false})}><Plus size={14}/>添加记忆</button>
    </div>
    <p>同一账号的智能体共享已启用的记忆。相关内容可能随问题发给所选模型。</p>
    <div ref={editor}>
    {draft && <div className="memory-edit">
      <label>标题<input maxLength={100} value={draft.title} onChange={e=>setDraft({...draft,title:e.target.value})} placeholder="例如 目标专业"/></label>
      <label>内容<textarea rows={5} maxLength={2000} value={draft.content} onChange={e=>setDraft({...draft,content:e.target.value})} placeholder="只填写希望保留的内容"/></label>
      {!draft.original && <label><input type="checkbox" checked={draft.private} onChange={e=>setDraft({...draft,private:e.target.checked})}/> 私密记忆，先保存并停用</label>}
      <p>新建的普通记忆默认启用。私密内容新增或更改后需另行确认引用。</p>
      <div className="memory-line">
        <button type="button" className="btn primary sm" disabled={busy||!draft.title.trim()||!draft.content.trim()} onClick={save}>确认保存长期记忆</button>
        <button type="button" className="btn sm" disabled={busy} onClick={()=>setDraft(undefined)}>取消</button>
      </div>
    </div>}
    {action && <div className="memory-edit" role="alert">
      <b>{action.operation==='remove'?'删除这条记忆？':'允许 AI 跨会话引用以下内容？'}</b>
      <p>{action.item.title} · {action.item.content}</p>
      <p>{action.operation==='remove'?'删除后所有版本都会清除，原对话仍保留。需要暂时停用可以选择归档。':'启用后，这段内容可能发送到当前账号使用的 AI 服务。'}</p>
      <div className="memory-line">
        <button type="button" className={'btn sm '+(action.operation==='remove'?'danger':'primary')} disabled={busy}
          onClick={()=>apply(action.item,{confirmed:true,enabled:true},action.operation==='remove')}>
          {action.operation==='remove'?'确认删除':'确认启用'}
        </button>
        <button type="button" className="btn sm" disabled={busy} onClick={()=>setAction(undefined)}>取消</button>
      </div>
    </div>}
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="memory-tools">
      <input type="search" aria-label="搜索长期记忆" placeholder="搜索标题、正文、来源" value={query} onChange={e=>setQuery(e.target.value)}/>
      <input type="datetime-local" step="1" aria-label="检索时间点" value={date} disabled={locked} onChange={e=>setDate(e.target.value)}/>
      <button className="btn sm" disabled={locked||!date||date===asOf} onClick={()=>at(date)}>查看当时记忆</button>
      {asOf&&<button className="btn sm" disabled={locked} onClick={()=>at('')}>回到现在</button>}
    </div>
    {asOf&&<p>正在回看 {asOf.replace('T',' ')} 的记录。修改前请先回到现在。</p>}
    <div className="memory-line">{(Object.keys(labels) as Status[]).map(key=>
      <button key={key} className="btn sm" disabled={locked} aria-pressed={filter===key} onClick={()=>setFilter(key)}>
        {labels[key]} {subset(key).length}
      </button>)}</div>
    {loading?<p>正在读取…</p>:!visible.length?<p>{query?'没有匹配的记忆':'本组暂无记忆'}</p>:visible.map(item=>{
      const prior=item.status==='conflicted'&&items.find(r=>r.id===item.parentId&&r.status==='active')
      return <article key={item.versionId}>
        <div className="memory-line">
          {item.pinned && <Pin size={14}/>}<b>{item.title}</b>
          {item.sensitive && <small><ShieldCheck size={13}/> 私密</small>}
          <small>{item.status==='active'?(item.enabled?'已启用':'已停用'):labels[item.status]}</small>
        </div>
        {prior&&<p className="memory-prior">原记忆 · {prior.content}</p>}
        <p>{prior&&'新内容 · '}{item.content}</p>
        <details>
          <summary>{item.source} · 版本 {item.versionId} · {item.validFrom}{item.validTo&&' 至 '+item.validTo}</summary>
          {item.quote&&<p>来源原文 · {item.quote}</p>}
          {item.supersededBy&&<p>后续版本 · {item.supersededBy}</p>}
          <p>引用 {item.accessCount} 次{item.lastAccess&&' · 最近引用 '+item.lastAccess}</p>
          {item.thread&&item.turnId&&<button className="btn sm" disabled={locked}
            onClick={()=>openSource(item.thread!,item.turnId!)}>查看原对话</button>}
        </details>
        {!asOf&&item.status!=='superseded'&&<div className="memory-line">
          {item.status==='conflicted'?<>
            <button className="btn sm primary" disabled={locked} onClick={()=>apply(item,{resolve:'accept'})}>接受新内容</button>
            <button className="btn sm" disabled={locked} onClick={()=>apply(item,{resolve:'reject'})}>拒绝新内容</button>
          </>:item.status==='archived'?
            <button className="btn sm" disabled={locked} onClick={()=>apply(item,{archived:false})}>恢复</button>:<>
          <button type="button" className="btn sm" disabled={locked} onClick={()=>setDraft({original:item,title:item.title,content:item.content,private:item.sensitive})}>编辑</button>
          <button type="button" className="btn sm" disabled={locked} onClick={()=>apply(item,{pinned:!item.pinned})}>{item.pinned?'取消置顶':'置顶'}</button>
          <button type="button" className="btn sm" disabled={locked} onClick={()=>item.enabled?apply(item,{enabled:false}):setAction({item,operation:'enable'})}>{item.enabled?'停用':'启用'}</button>
          <button className="btn sm" disabled={locked} onClick={()=>apply(item,{archived:true})}>归档</button>
          </>}
          <button type="button" className="btn sm danger" disabled={locked} onClick={()=>setAction({item,operation:'remove'})}>删除</button>
        </div>}
      </article>
    })}
  </section>
}

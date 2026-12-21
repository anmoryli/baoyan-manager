import { useCallback, useEffect, useState } from 'react'
import { Pin, Plus, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { useToast } from './ui'
import '../styles/memory.css'

type Memory = {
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
export default function MemorySettings() {
  const [items,setItems] = useState<Memory[]>([])
  const [query,setQuery] = useState('')
  const [draft,setDraft] = useState<Draft>()
  const [action,setAction] = useState<Action>()
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const [loading,setLoading] = useState(true)
  const [refresh,setRefresh] = useState(0)
  const toast=useToast()

  const reload=useCallback(()=>setRefresh(n=>n+1),[])
  useEffect(()=>{
    let active=true
    setLoading(true)
    api<{items:Memory[]}>('/api/memory')
      .then(res=>{if(active){setItems(res.items);setError('')}})
      .catch(err=>{if(active)setError(err.message)})
      .finally(()=>{if(active)setLoading(false)})
    return ()=>{ active=false }
  },[refresh])

  // 搜索词留在本机界面里，避免把私密检索内容拼到请求地址里。
  const norm=(s:string)=>s.normalize('NFKC').toLowerCase()
  const visible=items.filter(item=>[item.title,item.content,item.source].some(s=>norm(s).includes(norm(query.trim()))))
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
      if(changes.content) setQuery('')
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
      <button type="button" className="btn primary sm" disabled={locked}
        onClick={()=>setDraft({title:'',content:'',private:false})}><Plus size={14}/>添加记忆</button>
    </div>
    <p>记忆按账号保存在本机。启用后，相关内容可能随新问题发给 AI。置顶的启用项优先引用，每次最多选取 6 条。</p>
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
      <p>{action.operation==='remove'?'删除后无法从这里恢复。以前的对话仍保留原文。':'启用后，这段内容可能发送到当前账号使用的 AI 服务。'}</p>
      <div className="memory-line">
        <button type="button" className={'btn sm '+(action.operation==='remove'?'danger':'primary')} disabled={busy}
          onClick={()=>apply(action.item,{confirmed:true,enabled:true},action.operation==='remove')}>
          {action.operation==='remove'?'确认删除':'确认启用'}
        </button>
        <button type="button" className="btn sm" disabled={busy} onClick={()=>setAction(undefined)}>取消</button>
      </div>
    </div>}
    {error && <p role="alert">{error}</p>}
    <input type="search" aria-label="搜索长期记忆" placeholder="搜索标题、正文、来源" value={query} onChange={e=>setQuery(e.target.value)}/>
    {loading?<p>正在读取…</p>:!visible.length?<p>{query?'没有匹配的记忆':'还没有长期记忆'}</p>:visible.map(item=>
      <article key={item.id}>
        <div className="memory-line">
          {item.pinned && <Pin size={14}/>}<b>{item.title}</b>
          {item.sensitive && <small><ShieldCheck size={13}/> 私密</small>}
          <small>{item.enabled?'已启用':'已停用'}</small>
        </div>
        <p>{item.content}</p>
        <small>来自{item.source} · {item.updated_at}</small>
        <div className="memory-line">
          <button type="button" className="btn sm" disabled={locked} onClick={()=>setDraft({original:item,title:item.title,content:item.content,private:item.sensitive})}>编辑</button>
          <button type="button" className="btn sm" disabled={locked} onClick={()=>apply(item,{pinned:!item.pinned})}>{item.pinned?'取消置顶':'置顶'}</button>
          <button type="button" className="btn sm" disabled={locked} onClick={()=>item.enabled?apply(item,{enabled:false}):setAction({item,operation:'enable'})}>{item.enabled?'停用':'启用'}</button>
          <button type="button" className="btn sm danger" disabled={locked} onClick={()=>setAction({item,operation:'remove'})}>删除</button>
        </div>
      </article>
    )}
  </section>
}

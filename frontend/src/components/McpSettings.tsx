import { useEffect, useState } from 'react'
import { api } from '../lib/api'

type Tool={key:string; name:string; description:string; schema:object}
type Server={id:string; revision:string; name:string; url:string; authenticated:boolean; allowed:string[]; tools:Tool[]}

// 工具列表始终从本机读取。只有主动发现或确认调用时才联系外部服务。
export default function McpSettings(){
  const [items,setItems]=useState<Server[]>([])
  const [name,setName]=useState('')
  const [url,setUrl]=useState('')
  const [token,setToken]=useState('')
  const [reuse,setReuse]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [msg,setMsg]=useState('')
  const [tool,setTool]=useState('')
  const [args,setArgs]=useState('{}')
  const [preview,setPreview]=useState('')
  async function refresh(){
    const data=await api('/api/mcp')
    setItems(data.items)
  }
  useEffect(()=>{refresh().catch(e=>setError(e.message))},[])
  async function submit(path:string,body:object){
    setBusy(true);setError('');setMsg('');setPreview('')
    try{
      const data=await api('/api/mcp/'+path,{body})
      if(path==='preview'){
        setPreview(JSON.stringify(data.preview,null,2))
        return
      }
      setTool(''); setToken(''); setReuse(false)
      await refresh()
      setMsg(path==='discover'?'工具已更新，请逐项勾选允许使用的工具。':'工具授权已保存。')
    }catch(e:any){setError(e.message)}
    finally{setBusy(false)}
  }
  function authorize(s:Server,allowed:string[]){
    void submit('authorize',{id:s.id,revision:s.revision,allowed})
  }
  const existing=items.find(s=>s.url===url.trim())
  return <section style={{display:'grid',gap:12,minWidth:0}}>
    <h2>外部工具 · MCP</h2>
    <div className="dim">仅连接信任的 Streamable HTTP 服务。发现工具时只发送协议和连接凭据。AI 每次调用前都会请你确认，工具结果将提供给模型。</div>
    <div className="row wrap">
      <input className="input" aria-label="服务名称" placeholder="服务名称" style={{width:160}} value={name} onChange={e=>setName(e.target.value)}/>
      <input className="input grow" aria-label="服务地址" placeholder="https://…/mcp" value={url} onChange={e=>{setUrl(e.target.value);setToken('');setReuse(false)}}/>
      <input className="input" aria-label="访问令牌" type="password" autoComplete="off" placeholder="Bearer 令牌（可选）" style={{width:185}} value={token} onChange={e=>setToken(e.target.value)}/>
      {existing?.authenticated&&!token&&<label><input type="checkbox" checked={reuse} onChange={e=>setReuse(e.target.checked)}/>沿用已保存令牌</label>}
      <button type="button" className="btn primary" disabled={!name.trim()||!url.trim()||busy} onClick={()=>submit('discover',{name,url,token,reuse})}>{existing?'重新发现并重置授权':'连接并发现工具'}</button>
    </div>
    {existing&&<div className="dim">重新发现会清空本服务的工具授权。未勾选沿用且未输入新令牌时，成功连接后将清除旧凭据。</div>}
    {error&&<div role="alert" style={{color:'var(--err)'}}>{error}</div>}
    {msg&&<div role="status">{msg}</div>}
    {items.map(s=><details key={s.id} open style={{borderTop:'1px solid var(--divider)',paddingTop:12}}>
      <summary style={{cursor:'pointer'}}><b>{s.name}</b>　已授权 {s.allowed.length} / {s.tools.length}</summary>
      <div className="row wrap" style={{margin:'10px 0'}}>
        <span className="dim grow" style={{overflowWrap:'anywhere'}}>{s.url}</span>
        <button type="button" className="btn sm" disabled={busy} onClick={()=>{setName(s.name);setUrl(s.url);setReuse(s.authenticated);setToken('')}}>填入连接设置</button>
        <button type="button" className="btn sm" disabled={busy||!s.allowed.length} onClick={()=>authorize(s,[])}>撤销全部授权</button>
      </div>
      {s.tools.map(t=>{
        const checked=s.allowed.includes(t.key)
        return <div key={t.key} style={{padding:'8px 0',overflowWrap:'anywhere'}}>
          <label><input type="checkbox" checked={checked} disabled={busy} onChange={()=>authorize(s,checked?s.allowed.filter(k=>k!==t.key):[...s.allowed,t.key])}/> <b>{t.name}</b></label>　{t.description}
          {checked&&<button type="button" className="btn sm" onClick={()=>{setTool(tool===t.key?'':t.key);setArgs('{}');setPreview('')}}>参数预览</button>}
          {checked&&tool===t.key&&<>
            <pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(t.schema,null,2)}</pre>
            <textarea className="textarea" aria-label="JSON 调用参数" value={args} onChange={e=>{setArgs(e.target.value);setPreview('')}}/>
            <button type="button" className="btn soft" disabled={busy} onClick={()=>{
              try {void submit('preview',{name:t.key,arguments:JSON.parse(args)})} catch {setError('请填写合法的 JSON 对象')}
            }}>本机检查参数与发送范围</button>
            {preview&&<pre style={{whiteSpace:'pre-wrap'}}>{preview}</pre>}
          </>}
        </div>
      })}
    </details>)}
  </section>
}

import { useEffect, useState } from 'react'
import { Check, Plus, Server } from 'lucide-react'
import { api } from '../lib/api'
import './modelSettings.css'

type Profile = {
  id:string; name:string; model:string; base_url?:string
  mode?:'json_local'|'native'; has_key?:boolean
}
type Catalog = {items:Profile[]; selected:string}
type Draft = Profile & {api_key?:string; clear_key?:boolean}
const empty: Draft = {id:'', name:'', model:'', base_url:'', mode:'json_local'}

export default function ModelSettings({onChange}:{onChange?:()=>void}) {
  const [catalog,setCatalog] = useState<Catalog>({items:[],selected:''})
  const [draft,setDraft] = useState<Draft>()
  const [busy,setBusy] = useState('')
  const [message,setMessage] = useState('')
  const [failure,setFailure] = useState('')
  useEffect(()=>{
    const ctrl=new AbortController()
    api<Catalog>('/api/models',{signal:ctrl.signal}).then(setCatalog).catch(e=>{
      if(!ctrl.signal.aborted)setFailure(e.message)
    })
    return ()=>ctrl.abort()
  },[])

  // 编辑时只接收“已配置”标志。没有重新填写时继续使用系统凭据库里的密钥。
  async function run(action:'save'|'test'|'select'|'delete', item:Profile) {
    if (action==='delete'&&!confirm('确认移除“'+item.name+'”和本机密钥？移除当前模型后会改用默认服务。')) return
    setFailure('')
    setMessage('')
    setBusy(action+item.id)
    try {
      if(action==='test'){
        const result=await api('/api/models/test',{body:{id:item.id}})
        setMessage(item.name+' 连接成功 · '+result.model)
        return
      }
      if(action==='delete')await api('/api/models/'+item.id,{method:'DELETE'})
      if(action==='select')await api('/api/models/select',{body:{id:item.id}})
      if(action==='save'){
        await api('/api/models',{body:item})
        setDraft(undefined)
      }
      setCatalog(await api<Catalog>('/api/models'))
      setMessage(action==='save'?'已保存。可先测试连接，再选择使用。':action==='select'?'已选用 '+item.name:'已移除 '+item.name)
      onChange?.()
    } catch(e:any) {setFailure(e.message)}
    finally {setBusy('')}
  }
  const begin=(item?:Profile)=>{
    setMessage('')
    setFailure('')
    setDraft(item)
  }
  return <section className="model-settings" aria-label="模型管理">
    <header><strong><Server size={17}/> 模型服务</strong>
      <button type="button" className="btn" disabled={!!busy||!!draft} onClick={()=>begin(empty)}><Plus size={15}/>新增模型</button>
    </header>
    <p>当前账号可在默认服务和兼容 OpenAI 聊天接口的模型间切换。测试只发送 “Reply OK”，可能产生少量费用。</p>
    {draft&&<form onSubmit={e=>{e.preventDefault();run('save',draft)}} autoComplete="off">
      <label>配置名称<input required value={draft.name} maxLength={80} placeholder="例如 本机助手" onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
      <label>模型编号<input required value={draft.model} maxLength={256} placeholder="填写服务商提供的模型 ID" onChange={e=>setDraft({...draft,model:e.target.value})}/></label>
      <label>基础地址<input required type="url" readOnly={!!draft.id} value={draft.base_url} placeholder="http://127.0.0.1:11434/v1" onChange={e=>setDraft({...draft,base_url:e.target.value})}/></label>
      <small>{draft.id?'切换地址请新建配置，密钥只用于原地址。':'云端请填 HTTPS 地址。本机可用 localhost 或回环 IP，末尾省略 /chat/completions。'}</small>
      <label>API 密钥<input type="password" autoComplete="new-password" value={draft.api_key||''} disabled={draft.clear_key}
        placeholder={draft.has_key?'留空沿用已保存的密钥':'本机服务可留空'} onChange={e=>setDraft({...draft,api_key:e.target.value})}/></label>
      {draft.has_key&&/^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])([:/]|$)/i.test(draft.base_url||'')&&
        <label><input type="checkbox" checked={!!draft.clear_key} onChange={e=>setDraft({...draft,api_key:'',clear_key:e.target.checked})}/>清除本机密钥</label>}
      <label>工具调用<select value={draft.mode} onChange={e=>setDraft({...draft,mode:e.target.value as Draft['mode']})}>
        <option value="json_local">普通聊天 · 本机解析</option><option value="native">模型原生工具调用</option>
      </select></label>
      <footer><button type="button" className="btn" disabled={!!busy} onClick={()=>begin()}>取消</button><button type="submit" className="btn primary" disabled={!!busy}>保存配置</button></footer>
    </form>}
    {failure&&<p role="alert">{failure}</p>}
    {message&&<p role="status">{message}</p>}
    {catalog.items.map(item=><article key={item.id}>
      <strong>{item.name} {catalog.selected===item.id&&<small><Check size={14}/> 当前使用</small>}</strong>
      <p>{item.model}{item.base_url&&' · '+item.base_url}</p>
      <footer>
        {catalog.selected!==item.id&&<button type="button" className="btn" disabled={!!busy||!!draft} onClick={()=>run('select',item)}>使用</button>}
        <button type="button" className="btn" disabled={!!busy||!!draft} onClick={()=>run('test',item)}>{busy==='test'+item.id?'正在测试…':'测试连接'}</button>
        {item.id!=='default'&&<>
          <button type="button" className="btn" disabled={!!busy||!!draft} onClick={()=>begin(item)}>编辑</button>
          <button type="button" className="btn" disabled={!!busy||!!draft} onClick={()=>run('delete',item)}>移除</button>
        </>}
      </footer>
    </article>)}
  </section>
}

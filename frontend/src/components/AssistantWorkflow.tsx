import { useState } from 'react'
import { Download, FileText, FolderOpen, Paperclip, X } from 'lucide-react'
import { Modal } from './ui'
import { PdfViewer, usePanel } from './PdfViewer'
import { fileUrl } from '../lib/api'
import type { Turn } from '../lib/assistant'

const extensions = ['pdf','png','jpg','jpeg','bmp','webp','docx','txt']
const maxBytes = 200 * 1024 * 1024
export const bundleExample = '帮我整理华东师范大学的申请材料并合并成 PDF'

export function MaterialPicker({files, onChange, disabled}:{
  files:File[], onChange:(files:File[])=>void, disabled:boolean
}){
  const [visible,setVisible]=useState(false)
  const [draft,setDraft]=useState<File[]>([])
  const [skipped,setSkipped]=useState(0)
  const bytes=draft.reduce((total,f)=>total+f.size,0)
  const tooLarge=draft.length>100||bytes>maxBytes
  // 选择目录后仅取支持的文件。保留相对路径供核对，发送时只传文件名。
  function add(input:HTMLInputElement){
    const picked=Array.from(input.files||[])
    const allowed=picked.filter(f=>extensions.some(ext=>f.name.toLowerCase().endsWith('.'+ext)))
    setSkipped(n=>n+picked.length-allowed.length)
    setDraft(old=>[...old,...allowed])
    input.value=''
  }
  return <>
    <button className="btn ghost" disabled={disabled} onClick={()=>{
      setVisible(true);setDraft(files);setSkipped(0)
    }}><Paperclip size={15}/>{files.length?'已选 '+files.length+' 份':'添加材料'}</button>
    <Modal open={visible} title="授权本次整理材料" onClose={()=>setVisible(false)}
      footer={<><button className="btn" onClick={()=>setVisible(false)}>取消</button>
        <button className="btn primary" disabled={tooLarge||(!files.length&&!draft.length)}
          onClick={()=>{onChange(draft);setVisible(false);setDraft([])}}>{draft.length?'确认选用 '+draft.length+' 份':'移除全部'}</button></>}>
      <p>仅本次整理使用选中的文件。点击发送后由本机读取，文件内容不发给模型或学校。</p>
      <div className="pl-row">
        <label className="btn"><FileText size={16}/>选择文件<input hidden multiple type="file" aria-label="选择材料文件"
          accept={extensions.map(x=>'.'+x).join(',')} onChange={e=>add(e.currentTarget)}/></label>
        <label className="btn"><FolderOpen size={16}/>选择文件夹<input hidden multiple type="file" aria-label="选择材料目录"
          {...{webkitdirectory:''}} onChange={e=>add(e.currentTarget)}/></label>
        {!!draft.length&&<button className="btn ghost" onClick={()=>{setDraft([]);setSkipped(0)}}>清空</button>}
      </div>
      <p className="small muted">支持 PDF、图片、DOCX、TXT，共 {draft.length} 份 · {(bytes/1024/1024).toFixed(1)} MB</p>
      {!!skipped&&<p>已跳过 {skipped} 个不支持的文件。</p>}
      {tooLarge&&<p role="alert">每次最多 100 份，合计 200 MB，请移除部分材料。</p>}
      <div className="assistant-file-list">{draft.map((f,i)=><div key={i}>
        <span>{f.webkitRelativePath||f.name}</span>
        <button className="btn sm ghost" aria-label={'移除 '+f.name} onClick={()=>setDraft(old=>old.filter((_,j)=>i!==j))}><X size={14}/></button>
      </div>)}</div>
    </Modal>
  </>
}

export default function AssistantWorkflow({turn,send,disabled}:{turn:Turn,send:(value:string)=>void,disabled:boolean}){
  const {open}=usePanel()
  const task=turn.workflow
  if(!task)return null
  const pdf='/api/assistant/runs/'+encodeURIComponent(turn.id)+'/pdf'
  const title=task.draft?'申请材料草稿':'申请材料'
  return <section className="assistant-workflow">
    {!!task.items?.length&&<details open><summary>材料顺序 · {task.items.length} 项</summary>
      <ol>{task.items.map((item,i)=><li key={i}>{item.label}{!item.required&&'（选交）'}
        <div className="small muted">{item.matches.map(m=>m.name).join('、')||'未匹配'}</div>
      </li>)}</ol></details>}
    {!!task.missing?.length&&<p>还缺 {task.missing.join('、')}</p>}
    {task.warnings?.map((s,i)=><p key={i}>{s}</p>)}
    {task.sources?.map((s,i)=><div key={i} className="small muted">
      {s.verified?'已核验':'待核实'}　{/^https?:\/\//i.test(s.url)?<a href={s.url} target="_blank" rel="noreferrer">{s.title||s.url}</a>:s.title}
    </div>)}
    {!!task.choices?.length&&<div className="pl-row">{task.choices.map((s,i)=>
      <button className="btn" disabled={disabled} key={i} onClick={()=>send(s)}>{s}</button>)}</div>}
    {task.pdf&&<div className="pl-row">
      <strong>{title} · {task.pages} 页</strong>
      <button className="btn" onClick={()=>open(title,<PdfViewer key={pdf} src={pdf} mode="scroll" width={640}/>,pdf)}>预览 PDF</button>
      <a className="btn primary" href={fileUrl(pdf+'?download=1')} download={title+'.pdf'}><Download size={15}/>下载 PDF</a>
    </div>}
  </section>
}

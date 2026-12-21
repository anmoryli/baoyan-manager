import { useState } from 'react'
import { FileUp } from 'lucide-react'
import { api } from '../lib/api'
import { batchGrowth, type GrowthRecord } from '../lib/growth'
import { Modal, useToast } from './ui'

type Course = Record<string,string>
type Entry = { data:Course; selected:boolean; note:string; duplicate:boolean }
const fields:Course={name:'课程名称',term:'学期',credit:'学分',score:'成绩',gpa:'绩点',code:'课程代码',category:'类别',exam:'考试性质',attempt:'修读次数'}
export const courseIdentity=(d:Record<string,any>)=>[d.term,d.code||d.name,d.attempt||'1'].join('|')

function issue(d:Course) {
  if(!d.name?.trim()||!d.term?.trim())return '请补齐课程名和学期'
  if(!d.credit?.trim()||!(Number(d.credit)>=0))return '请检查学分'
  if(d.score==='绩点制'&&!d.gpa?.trim())return '请核对原件绩点'
  if(!/^(?:绩点制|[A-F][+-]?|优秀?|良好?|中等?|及格|不及格|CR|P|NP|合格|不合格|通过|未通过|不通过|免修)$/.test(d.score)&&(!d.score?.trim()||!(Number(d.score)>=0&&Number(d.score)<=100)))return '请核对百分制或等级成绩'
  if(d.attempt&&(!Number.isInteger(Number(d.attempt))||Number(d.attempt)<1))return '修读次数请填正整数'
  if(d.gpa&&!(Number(d.gpa)>=0))return '请检查绩点'
  return ''
}

export default function TranscriptImport({courses,onSaved}:{courses:GrowthRecord[];onSaved:()=>Promise<void>}){
  const [busy,setBusy]=useState('')
  const [entries,setEntries]=useState<Entry[]>([])
  const [warnings,setWarnings]=useState<string[]>([])
  const [file,setFile]=useState<File>()
  const [archive,setArchive]=useState(false)
  const [error,setError]=useState('')
  const toast=useToast()
  const existing=new Map(courses.map(r=>[courseIdentity(r.data),r]))
  const selected=entries.filter(r=>r.selected)
  const review=entries.filter(r=>r.note&&!r.duplicate)
  const duplicates=entries.filter(r=>r.duplicate).length

  async function parse(f:File){
    setBusy('正在本机识别…');setError('');setFile(f);setArchive(false)
    try {
      const body=new FormData()
      body.append('file',f)
      const result=await api<{rows:Course[];warnings:string[]}>('/api/import/transcript',{body})
      if(!result.rows.length)throw Error(result.warnings?.join(' ')||'未找到课程，请换一份清晰的成绩单')
      const seen=new Map<string,Entry>()
      // 批次内重行与库中同一门课分开判断，有变化时展示差异并等待本人确认。
      const items=result.rows.map(data=>{
        const id=courseIdentity(data)
        const first=seen.get(id)
        const old=existing.get(id)?.data || first?.data
        const diff=old?Object.keys(fields).filter(k=>data[k]&&String(old[k]??'')!==data[k])
          .map(k=>fields[k]+' '+(old[k]||'空')+' → '+data[k]).join('，'):''
        const duplicate=!!old&&!diff&&!issue(data)
        const note=duplicate?'重复': [issue(data)||data.review,diff].filter(Boolean).join(' · ')
        const item={data,selected:!note,note,duplicate}
        if(first&&diff){
          first.note='同一份成绩单里有两条不同的记录，请选择正确的一条'
          first.selected=false
        }
        if(!old&&!issue(data)&&!data.review)seen.set(id,item)
        return item
      })
      setWarnings(result.warnings||[]);setEntries(items)
    }catch(e:any){setError(e.message)}
    finally{setBusy('')}
  }

  async function save(){
    setBusy('保存中…');setError('')
    try {
      const seen=new Set<string>()
      const changes=selected.map(({data})=>{
        const id=courseIdentity(data)
        if(seen.has(id))throw Error('同批次课程重复：'+data.name+'，请核对修读次数')
        seen.add(id)
        const reason=issue(data)
        if(reason)throw Error((data.name||'课程')+' · '+reason)
        const before=existing.get(id)
        const next={...before?.data,...Object.fromEntries(Object.entries(data).filter(([,v])=>v!==''))}
        if(before&&before.data.score!==data.score&&!data.gpa)next.gpa=''
        delete next.review
        delete next.raw
        return {kind:'course',title:data.name,data:next,id:before?.id,revision:before?.revision}
      })
      if(archive&&file){
        const body=new FormData()
        body.append('file',file)
        const {materials:[material]}=await api('/api/materials/import',{body})
        for(const item of changes)Object.assign(item.data,{materialId:material.id,versionId:material.current_version_id})
      }
      await batchGrowth(changes)
      setEntries([])
      toast.push('已导入 '+changes.length+' 门课程','ok')
      await onSaved()
    }catch(e:any){setError(e.message)}
    finally{setBusy('')}
  }

  function line(entry:Entry){
    const d=entry.data
    const update=(next:Partial<Entry>)=>setEntries(old=>old.map(e=>e===entry?{...e,...next}:e))
    const prior=existing.get(courseIdentity(d))
    // 改学期、代码或次数后可能正好命中另一条旧记录，需重新勾选确认。
    function edit(k:string,value:string){
      const data={...d,[k]:value}
      const target=existing.get(courseIdentity(data))
      update({data,selected:target&&target!==prior?false:entry.selected})
    }
    return <div className="st-import-row" key={entries.indexOf(entry)}>
      <input aria-label={'导入 '+d.name} type="checkbox" checked={entry.selected} onChange={e=>update({selected:e.target.checked})}/>
      <details>
        <summary>{d.name||'未识别课程'} · {d.term||'学期待补'} · {d.credit||'—'} 学分 · {d.score||'—'}{d.gpa&&' · 绩点 '+d.gpa}
          {entry.note&&<small>{entry.note}</small>}{prior&&!entry.duplicate&&<b> 勾选将更新原成绩 {prior.data.score}</b>}</summary>
        <p>{d.source}　{d.raw}</p>
        <div className="st-grid">{Object.entries(fields).map(([k,label])=><label key={k}>{label}
          <input value={d[k]||''} onChange={e=>edit(k,e.target.value)}/></label>)}</div>
      </details>
    </div>
  }
  return <div>
    <label className="btn primary st-upload"><FileUp size={16}/>{busy||'上传成绩单'}
      <input type="file" aria-label="上传成绩单" accept=".pdf,.png,.jpg,.jpeg,.webp,.xlsx,.csv" disabled={!!busy} onChange={e=>{
        const f=e.target.files?.[0]; if(f)void parse(f);e.target.value=''
      }}/>
    </label>
    {!entries.length&&error&&<p role="alert">{error}</p>}
    <Modal open={!!entries.length} wide title={'识别到 '+entries.length+' 门课程'} onClose={()=>{if(!busy){setEntries([]);setError('')}}}
      footer={<><button className="btn" disabled={!!busy} onClick={()=>{setEntries([]);setError('')}}>取消</button>
        <button className="btn primary" disabled={!!busy||!selected.length} onClick={save}>导入 {selected.length} 门课程</button></>}>
      <div className="study-page">
        {error&&<p role="alert">{error}</p>}
        <p>{file?.name} · 已选 {selected.length} 门，跳过重复 {duplicates} 门</p>
        {warnings.map((w,i)=><p role="alert" key={i}>{w}</p>)}
        {!!review.length&&<><h3>待确认 {review.length} 门</h3><p>点课程展开修改，勾选后一起导入。未勾选的行会跳过。</p>{review.map(line)}</>}
        <details open={!review.length&&entries.length<10}><summary>查看已识别课程与重复项</summary>
          {entries.filter(e=>!e.note||e.duplicate).map(line)}</details>
        <label><input type="checkbox" checked={archive} onChange={e=>setArchive(e.target.checked)}/> 同时把成绩单原件保存到材料库</label>
      </div>
    </Modal>
  </div>
}

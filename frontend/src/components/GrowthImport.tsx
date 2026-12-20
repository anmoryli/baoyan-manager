import { useState } from 'react'
import { api } from '../lib/api'
import { FileUp } from 'lucide-react'
import '../styles/growthImport.css'

type Row = Record<string, string>
type Sheet = { label: string; rows: string[][]; scanned: boolean }
type Props = { fields: Row; onRows: (rows: Row[]) => void; textMode?: boolean }
const aliases: Record<string,string[]> = {
  竞赛名称: ['名称','赛事名称','比赛名称','竞赛项目'], 类别: ['竞赛类别','认定类别'], 级别: ['等级','竞赛级别'],
  课程名称: ['课程名','课程'], 课程代码: ['课程编号','课程号'], 官方编号: ['竞赛编号','编号'],
}

// 先选工作表和表头，再核对列。原件另存时锁定版本，后续替换材料仍能回查当时的文件。
export default function GrowthImport({fields, onRows, textMode=false}: Props) {
  const [file,setFile] = useState<File>()
  const [sheets,setSheets] = useState<Sheet[]>([])
  const [index,setIndex] = useState(0)
  const [all,setAll] = useState(false)
  const [line,setLine] = useState(1)
  const [mapping,setMapping] = useState<Record<string,number>>({})
  const [archive,setArchive] = useState(false)
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const sheet = sheets[index]
  const headers = sheet?.rows[line-1] || []
  function reset() {
    setMapping({}); setIndex(0); setLine(1); setSheets([]); setAll(false); setError('')
  }
  async function read(next:File) {
    reset(); setBusy(true); setFile(next)
    try {
      const body = new FormData()
      body.append('file',next)
      if(textMode) body.append('text','1')
      const result = await api('/api/import/preview',{body})
      setSheets(result.sheets); setAll(textMode)
    } catch (e:any) {setError(e.message)}
    finally {setBusy(false)}
  }
  function column(key:string, labels:string[]) {
    if (textMode) return key===Object.keys(fields)[0]?0:-1
    if(key in mapping) return mapping[key]
    const name=fields[key]
    return labels.findIndex(x=>[name,...aliases[name]||[]].includes(x.replace(/\s/g,'')))
  }
  async function accept() {
    if(!file) return
    setBusy(true); setError('')
    try {
      const rows:Row[]=[]
      for(const block of all?sheets:[sheet]) {
        // PDF 续页可能省略表头，这时沿用首页的列位置，从第一行读起。
        const continuation=all && block!==sheet && file.name.toLowerCase().endsWith('.pdf') &&
          line>0 && block.rows[line-1]?.join('|')!==headers.join('|')
        const labels=continuation?headers:block.rows[line-1]||headers
        const start=textMode||continuation?0:line
        for(let i=start;i<block.rows.length;i++) {
          const cells=block.rows[i]
          if(!cells.some(Boolean) || (!textMode && cells.join('|')===headers.join('|'))) continue
          const row:Row={}
          for(const key of Object.keys(fields)) row[key]=cells[column(key,labels)]||''
          if(!Object.values(row).some(Boolean)) throw Error(block.label+' 第 '+(i+1)+' 行没有匹配字段，请检查表头或单独选择工作表')
          row.source=[file.name,block.label,textMode?'':'第 '+(i+1)+' 行'].filter(Boolean).join(' · ')
          if(block.scanned) row.ocr='1'
          rows.push(row)
        }
      }
      if(!rows.length) throw Error('请检查表头位置，未找到数据行')
      if(archive) {
        const body=new FormData()
        body.append('file',file)
        const {materials:[material]}=await api('/api/materials/import',{body})
        for(const row of rows) {
          row.materialId=String(material.id)
          row.versionId=String(material.current_version_id)
        }
      }
      await onRows(rows)
      reset()
    } catch(e:any) {setError(e.message)}
    finally {setBusy(false)}
  }
  return <div className="gi">
    <div className="row wrap">
      <label className="btn soft"><FileUp size={16}/>{busy?'处理中…':'选择文件'}
        <input type="file" hidden disabled={busy} accept=".xlsx,.csv,.pdf,.png,.jpg,.jpeg,.webp" onChange={e=>{
          const f=e.target.files?.[0]; if(f) void read(f); e.target.value=''
        }}/>
      </label>
      <span className="dim">{sheet?file?.name:'Excel (.xlsx)、CSV、PDF 或扫描图片 · 最大 20 MB'}</span>
    </div>
    {error && <p role="alert">{error}</p>}
    {sheet && <fieldset disabled={busy}>
      <div className="row wrap">
        <select aria-label="预览工作表" className="select" value={index} onChange={e=>{setIndex(+e.target.value);setLine(1);setMapping({})}}>
          {sheets.map((s,i)=><option value={i} key={i}>{s.label} · {s.rows.length} 行</option>)}
        </select>
        {sheets.length>1 && <label><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/>全部{!textMode && '同格式'}表页</label>}
        {!textMode && <label>表头行（无表头填 0）<input type="number" min={0} max={sheet.rows.length} value={line} className="input" style={{width:80}} onChange={e=>{setLine(Math.max(0,Math.floor(+e.target.value)));setMapping({})}}/></label>}
      </div>
      {sheet.scanned && <p>扫描识别结果请逐行对照原件。</p>}
      <div className="gi-table"><table><tbody>{sheet.rows.map((r,i)=><tr key={i} className={i===line-1?'marked':''}><th>{i+1}</th>{r.map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody></table></div>
      {!textMode && <div className="gi-map">{Object.entries(fields).map(([k,label])=><label key={k}>{label}
        <select className="select sm" value={column(k,headers)} onChange={e=>setMapping({...mapping,[k]:+e.target.value})}>
          <option value={-1}>跳过</option>
          {Array.from({length:sheet.rows.reduce((n,r)=>Math.max(n,r.length),0)},(_,i)=><option key={i} value={i}>{i+1} · {headers[i]||'未命名'}</option>)}
        </select></label>)}</div>}
      <div className="row wrap">
        <label><input type="checkbox" checked={archive} onChange={e=>setArchive(e.target.checked)}/>同时将原件存入本机材料库</label>
        <button type="button" className="btn primary" onClick={accept}>带入核对</button>
        <button type="button" className="btn" onClick={reset}>取消预览</button>
      </div>
    </fieldset>}
  </div>
}

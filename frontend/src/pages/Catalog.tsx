import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import GrowthImport from '../components/GrowthImport'
import { api, fileUrl } from '../lib/api'
import { batchGrowth, GrowthRecord, listGrowth, saveGrowth } from '../lib/growth'
import { compare, exportProblems, fields, identity, metadata, Row, version } from '../lib/catalog'

const blank={issuer:'',audience:'全校',year:String(new Date().getFullYear()),edition:'初版'}
const change=(r:GrowthRecord,active:boolean)=>({...r,data:{...r.data,active}})
function origin(row:Row) {
  if(!row.materialId) return row.source||'手工录入'
  return <a download href={fileUrl('/api/materials/'+row.materialId+'/file?version='+row.versionId)}>{row.source}</a>
}

export default function Catalog() {
  const [records,setRecords]=useState<GrowthRecord[]>([])
  const [projects,setProjects]=useState<GrowthRecord[]>([])
  const [history,setHistory]=useState<GrowthRecord[]>([])
  const [restoreId,setRestoreId]=useState(0)
  const [draft,setDraft]=useState<GrowthRecord>()
  const [meta,setMeta]=useState<Row>(blank)
  const [rows,setRows]=useState<Row[]>([])
  const [skip,setSkip]=useState<number[]>([])
  const [stop,setStop]=useState<number[]>([])
  const [msg,setMsg]=useState('')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [page,setPage]=useState(0)
  const [view,setView]=useState('')
  const [filter,setFilter]=useState<Row>({})
  const [edition,setEdition]=useState('')
  const [date,setDate]=useState('')
  const [selected,setSelected]=useState<number>()
  const {matches,missing}=useMemo(()=>compare(rows,records,meta),[rows,records,meta])
  const filtered=matches.filter(m=>!view||m.status===view)
  const chosen=matches.filter(m=>['新增','更新'].includes(m.status)&&!skip.includes(m.index))
  const affected=(id?:number)=>projects.filter(p=>id && p.data.catalogId===id).map(p=>p.title).join('、')
  const found=records.find(r=>r.id===selected)
  const restore=history.find(h=>h.id===restoreId)
  const targetIds=new Set<number>(restore?.data.ids)
  const switches=restore?records.filter(r=>r.data.issuer===restore.data.issuer&&r.data.audience===restore.data.audience&&r.data.active!==targetIds.has(r.id)):[]
  const visible=records.filter(r=>(edition?version(r.data)===edition:r.data.active) &&
    Object.entries(filter).every(([k,v])=>String(k==='search'?Object.values(r.data).join(' '):r.data[k]||'').toLowerCase().includes(v.toLowerCase())))
  async function run(fn:()=>Promise<void>) {
    setError(''); setMsg(''); setBusy(true)
    try {await fn()} catch(e:any){setError(e.message)} finally {setBusy(false)}
  }
  async function reload(){
    const [catalog,items,drafts,snapshots]=await Promise.all([listGrowth('catalog'),listGrowth('project'),listGrowth('catalog_draft'),listGrowth('catalog_history')])
    setHistory(snapshots)
    setRecords(catalog);setProjects(items);setDraft(drafts[0])
  }
  useEffect(()=>{void run(reload)},[])
  function open(data:{rows:Row[],meta:Row,skip?:number[],stop?:number[]}) {
    setRows(data.rows);setMeta(data.meta);setSkip(data.skip||[]);setStop(data.stop||[]);setPage(0);setView('')
  }
  async function persist(next:Row[],excluded=skip,stopped=stop) {
    const saved=await saveGrowth('catalog_draft','竞赛目录校对',{rows:next,meta,skip:excluded,stop:stopped},draft)
    setDraft(saved)
  }
  const update=(index:number,patch:Row)=>setRows(rows.map((r,i)=>i===index?{...r,...patch}:r))
  // 只存当前生效的记录号，恢复时同一学院后来新增的项目也会一起切换。
  function snapshot({issuer,audience}:Row) {
    const active=records.filter(r=>r.data.active&&r.data.issuer===issuer&&r.data.audience===audience)
    const label=[...new Set(active.map(r=>version(r.data)))].join('、')
    return {kind:'catalog_history',title:label||issuer+' · '+audience+' · 空目录',data:{issuer,audience,ids:active.map(r=>r.id)}}
  }
  async function switchEdition(){
    if(!restore||!switches.length) return
    await batchGrowth([snapshot(restore.data),...switches.map(r=>change(r,targetIds.has(r.id)))])
    setRestoreId(0);setEdition('');setSelected(undefined)
    await reload();setMsg('已恢复整批目录，原有报名记录和获奖依据保持不变')
  }
  // 一次事务完成旧记录停用、新版入库和剩余问题行暂存。
  async function publish(){
    if(!Object.keys(metadata).every(k=>meta[k]?.trim())) throw Error('请补全目录的发布单位、适用范围、年度和修订批次')
    const {operator}=await api('/api/import/operator')
    const items:Parameters<typeof batchGrowth>[0]=missing.filter(r=>stop.includes(r.id)).map(r=>change(r,false))
    const stamp=new Date().toLocaleString()
    for(const {row,old} of chosen) {
      if(old) items.push(change(old,false))
      const alias=[row.alias,old?.data.alias,old?.title!==row.name?old?.title:''].filter(Boolean)
      items.push({kind:'catalog',title:row.name,data:{...row,...meta,alias:[...new Set(alias.flatMap(s=>s.split('、')))].join('、'),active:true,operator,stamp,favorite:old?.data.favorite||false}})
    }
    if(!items.length) throw Error('请勾选需要写入的项目')
    const before=snapshot(meta)
    if(before.data.ids.length) items.push(before)
    const remaining=matches.filter(m=>m.problem||skip.includes(m.index)).map(m=>m.row)
    items.push({kind:'catalog_draft',title:'竞赛目录校对',id:draft?.id,revision:draft?.revision,data:{meta,rows:remaining}})
    await batchGrowth(items)
    open({meta,rows:remaining});setEdition('');setSelected(undefined)
    setMsg('已写入 '+chosen.length+' 条，剩余待核对 '+remaining.length+' 条')
    await reload()
  }
  async function activate(target:GrowthRecord){
    const current=records.filter(r=>r.data.active&&r.data.issuer===target.data.issuer&&r.data.audience===target.data.audience&&identity(r.data)===identity(target.data))
    await batchGrowth([snapshot(target.data),...current.map(r=>change(r,false)),change(target,true)])
    await reload();setEdition('');setMsg('已切回该条历史记录')
  }
  return <div className="main-inner catalog-page">
    <div className="page-head"><div className="grow"><h1>官方竞赛清单 <span className="tag info">{records.filter(r=>r.data.active).length} 项启用</span></h1>
      <div className="page-desc">核对学校认定范围，再按当届通知报名。历史参赛记录沿用原来的目录依据。</div></div>
      <Link className="btn" to="/projects">参赛记录</Link>
    </div>
    {error&&<p role="alert">{error}</p>}{msg&&<p role="status">{msg}</p>}
    <div className="catalog-block">
      <div className="gi-map">{Object.entries(metadata).map(([k,label])=><label key={k}>{label}
        <input className="input" value={meta[k]} placeholder={label} onChange={e=>{setMeta({...meta,[k]:e.target.value});setStop([])}}/></label>)}</div>
      {!rows.length && <>
        <GrowthImport fields={fields} onRows={async incoming=>{await persist(incoming,[],[]);open({meta,rows:incoming})}}/>
        <div className="row wrap">
          <button className="btn" onClick={()=>open({meta,rows:[{}]})}>手动添加</button>
          {draft?.data.rows?.length>0&&<button className="btn soft" onClick={()=>open(draft!.data as any)}>恢复上次校对 · {draft?.data.rows.length} 行</button>}
        </div>
      </>}
      {rows.length>0 && <>
        <div className="row wrap">
          {['','新增','更新','重复','待核对'].map(s=><button key={s} className={'btn sm '+(view===s?'soft':'')} onClick={()=>{setView(s);setPage(0)}}>{s||'全部'} {matches.filter(m=>!s||s===m.status).length}</button>)}
          <button className="btn sm" disabled={!matches.some(m=>m.problem)} onClick={()=>exportProblems(matches.filter(m=>m.problem).map(m=>({...m.row,reason:m.problem})))}>导出问题行</button>
        </div>
        <div className="gi-table"><table><thead><tr><th>勾选入库</th>{Object.values(fields).map(k=><th key={k}>{k}</th>)}<th>原件位置</th></tr></thead>
        <tbody>{filtered.slice(page*30,page*30+30).map(({index,row,status,old,problem})=><tr key={index}>
          <td><label><input type="checkbox" checked={!problem&&status!=='重复'&&!skip.includes(index)} disabled={!!problem||status==='重复'}
            onChange={e=>setSkip(e.target.checked?skip.filter(i=>i!==index):[...skip,index])}/>{status}</label>
            <small>{problem}</small>{row.ocr==='1'&&<button className="btn sm" onClick={()=>update(index,{ocr:'已复核'})}>已核对</button>}
            {old&&<small>关联参赛 {affected(old.id)||'无'}</small>}
          </td>
          {Object.keys(fields).map(k=><td key={k}><input aria-label={fields[k]} className="input" value={row[k]||''} onChange={e=>update(index,{[k]:e.target.value})}/>
            {old&&old.data[k]!==row[k]&&<small>原值 {old.data[k]||'空'}</small>}</td>)}
          <td>{origin(row)}</td></tr>)}</tbody></table></div>
        <div className="row wrap"><button className="btn sm" disabled={page===0} onClick={()=>setPage(page-1)}>上一页</button>{page+1} / {Math.max(1,Math.ceil(filtered.length/30))}
          <button className="btn sm" disabled={(page+1)*30>=filtered.length} onClick={()=>setPage(page+1)}>下一页</button>
          <button className="btn sm" onClick={()=>{setRows([...rows,{}]);setView('');setPage(Math.floor(rows.length/30))}}>补一行</button></div>
        <details><summary>本次缺失 {missing.length} 项 · 仅停用勾选项</summary>
          {missing.map(r=><div key={r.id}><label><input type="checkbox" checked={stop.includes(r.id)} onChange={e=>setStop(e.target.checked?[...stop,r.id]:stop.filter(i=>i!==r.id))}/>{r.title} · {r.data.track} {r.data.group} · {version(r.data)} · 关联参赛 {affected(r.id)||'无'}</label></div>)}</details>
        <div className="row wrap"><button className="btn primary" disabled={busy} onClick={()=>run(publish)}>确认写入 {chosen.length} 项 · 停用 {stop.length} 项</button>
          <button className="btn" disabled={busy} onClick={()=>run(async()=>{await persist(rows);setMsg('已保存校对进度')})}>保存校对进度</button>
          <button className="btn" disabled={busy} onClick={()=>open({meta,rows:[]})}>关闭校对</button></div>
      </>}
    </div>
    <div className="catalog-block">
      {history.length>0&&<details><summary>切回历史目录</summary>
        <div className="row wrap"><select className="select" aria-label="历史目录" value={restoreId} onChange={e=>setRestoreId(+e.target.value)}>
          <option value={0}>选择历史时间与适用范围</option>
          {history.map(h=><option key={h.id} value={h.id}>{h.updated_at} · {h.title} · {h.data.ids.length} 项</option>)}
        </select>
        <button className="btn" disabled={busy||!switches.length||rows.length>0} onClick={()=>run(switchEdition)}>确认切换 {switches.length} 项</button></div>
        {rows.length>0&&<p>请先保存并关闭校对。</p>}
        {switches.length>0&&<div className="gi-table"><table><tbody>{switches.map(r=><tr key={r.id}><td>{r.data.active?'停用':'启用'}</td><td>{r.title} · {r.data.track} {r.data.group}</td><td>{version(r.data)}</td><td>关联参赛 {affected(r.id)||'无'}</td></tr>)}</tbody></table></div>}
      </details>}
      <div className="row wrap"><select className="select" aria-label="查看目录" value={edition} onChange={e=>setEdition(e.target.value)}>
        <option value="">当前启用的目录</option>{[...new Set(records.map(r=>version(r.data)))].map(v=><option key={v}>{v}</option>)}</select>
        <span className="dim">匹配 {visible.length} 项</span>
        <label><input type="checkbox" checked={!!filter.favorite} onChange={e=>setFilter({...filter,favorite:e.target.checked?'true':''})}/>只看收藏</label>
      </div>
      <div className="gi-map">{Object.entries({search:'名称、别名或关键词',subject:'学科',track:'赛道',grade:'年级',category:'类别',audience:'学院或专业',year:'年度'}).map(([k,label])=>
        <input key={k} aria-label={label} placeholder={label} className="input" value={filter[k]||''} onChange={e=>setFilter({...filter,[k]:e.target.value})}/>)}</div>
      {found&&<section>
        <div className="row wrap"><h2 className="grow">{found.title}</h2>
          <button className="btn" onClick={()=>setSelected(undefined)}>收起详情</button></div>
        <p>{version(found.data)} · 导入人 {found.data.operator} · {found.data.stamp} · {origin(found.data)}</p>
        <div className="gi-map">{Object.entries(fields).filter(([k])=>found.data[k]).map(([k,label])=><label key={k}>{label}<b style={{overflowWrap:'anywhere'}}>{found.data[k]}</b></label>)}</div>
        <p>本届报名通知　{found.data.notice||'待补公告'}　截止日期　{found.data.deadline||'待核对'}</p>
        <div className="row wrap">
          {found.data.active?<Link className="btn primary" to={'/projects?catalog='+found.id}>去参赛</Link>:<button disabled={busy} className="btn" onClick={()=>run(()=>activate(found))}>启用这条历史记录</button>}
          <Link className="btn soft" to={'/growth?tab=coach&select='+found.id}>AI 评估参赛建议</Link>
          <button disabled={busy} className="btn" onClick={()=>run(async()=>{
            await saveGrowth('catalog',found.title,{...found.data,favorite:!found.data.favorite},found);await reload()
          })}>{found.data.favorite?'取消收藏':'收藏'}</button>
          <button className="btn" disabled={rows.length>0} onClick={()=>open({meta:Object.fromEntries(Object.keys(metadata).map(k=>[k,found.data[k]])),rows:[{...found.data}]})}>修订条目</button>
          <input className="input" aria-label="查公告时间" style={{width:210}} type="datetime-local" value={date} onChange={e=>setDate(e.target.value)}/>
          <button className="btn" disabled={!date||busy} onClick={()=>run(async()=>{
            await api('/api/events',{body:{title:'查报名公告 · '+found.title,starts_at:date,note:version(found.data)}})
            setDate('');setMsg('查公告提醒已加入日程')
          })}>提醒查公告</button>
        </div>
      </section>}
      {visible.length?<div className="gi-table"><table><thead><tr><th>类别 / 级别</th><th>竞赛名称</th><th>赛道 / 组别</th><th>适用范围</th><th>年度</th><th>原件</th></tr></thead>
        <tbody>{visible.map(r=><tr key={r.id}><td>{r.data.category} {r.data.level}</td><td><button className="btn soft" style={{whiteSpace:'normal'}} onClick={()=>setSelected(r.id)}>{r.data.favorite?'★ ':''}{r.title}</button>{!r.data.active&&<small>历史记录</small>}</td>
          <td>{r.data.track} {r.data.group}</td><td>{r.data.audience} {r.data.scope}</td><td>{r.data.year}</td><td>{origin(r.data)}</td></tr>)}</tbody></table></div>:<p className="dim">{records.length?'未找到匹配条目，请更换筛选条件。':'选择学校发布的目录，核对表头和竞赛类别后即可建立清单。'}</p>}
    </div>
  </div>
}

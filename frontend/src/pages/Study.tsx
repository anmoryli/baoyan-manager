import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, fileUrl } from '../lib/api'
import { requireCurrentPolicies } from '../lib/planning'
import { batchGrowth, deleteGrowth, listGrowth, saveGrowth, type GrowthRecord } from '../lib/growth'
import { Modal, useToast } from '../components/ui'
import GrowthImport from '../components/GrowthImport'
import '../styles/study.css'

type Data = Record<string, any>
type Row = GrowthRecord
const tabs: Record<string,string> = {course:'成绩单', rank:'官方排名', candidate:'选课模拟', studyRule:'计算规则', threshold:'资格门槛', claim:'成果认定', studySnapshot:'方案对比'}
const course = {name:'课程名称', term:'学期', code:'课程代码', category:'课程类别', credit:'学分', score:'成绩', gpa:'绩点', exam:'考试性质', attempt:'修读次数', exclude:'计入范围', source:'来源'}
const fields: Record<string,Record<string,string>> = {
  course, candidate:course,
  rank:{tie:'并列名次口径',scope:'范围', date:'统计日期', place:'官方名次', total:'总人数', source:'官方依据'},
  studyRule:{policy:'政策原文与依据', scale:'满绩点', mapping:'分数下限=绩点，逗号分隔', repeat:'重修处理', pass:'及格线', graduate:'毕业所需学分', target:'目标绩点', remaining:'剩余计绩学分', scope:'排名范围', batch:'申报批次', basis:'学业分来源',weight:'学业权重 %',bonusWeight:'加分权重 %',rounding:'保留两位小数', caps:'类别=上限，逗号分隔', cap:'总加分上限', stack:'同一作品', official:'校方最终综合分', conclusion:'校方资格结论'},
  threshold:{name:'条件名称', metric:'数据来源', op:'比较方式', target:'要求值', current:'手填当前值', group:'任选组名（空为必选）', exception:'已获豁免的依据', source:'条款与证明', deadline:'补齐期限'},
  claim:{name:'成果名称', batch:'申报批次', category:'类别', certificate:'证书编号', work:'同一作品标识', state:'认定状态', value:'核准实分或预估基础分', level:'奖级系数', author:'署名系数', role:'角色系数', source:'证明材料', reason:'审核意见与凭据'},
  studySnapshot:{name:'方案名称',date:'统计日期'}
}
const defaults:Data = {scale:'4',repeat:'待核对', pass:'60', scope:'专业',weight:'90',bonusWeight:'100',stack:'取最高'}
const choices: Record<string,string[]> = {
  tie:['按官方名次','待核对'],basis:['加权均分','绩点折百分制'],rounding:['总分四舍五入','总分截尾','先舍入学业分'],repeat:['待核对','最高','最新','全部'], scope:['专业','班级'], stack:['取最高','累加'],
  metric:['手填','排名比例','学分','绩点','均分','加分','综合分'], op:['至少','至多'], exclude:['计入','排除'],
  state:['草稿','提交','退回','补交','核准','驳回','复核','假设']
}
const hints:Record<string,string> = {
  course:'成绩可用换算表，教务处提供的绩点优先。通过制填“通过”，重修沿用课程代码并递增修读次数。',
  rank:'按统计日排列，比例为名次 ÷ 总人数 × 100%。资格按所选范围的最新记录计算。',
  candidate:'候选课只进入假设列。重修时请填写同一课程代码和递增的修读次数。可将候选课改为排除并分别保存快照来对比选课方案。',
  studyRule:'按本院政策核对参数。综合分 = 学业分 × 学业权重 + 封顶后加分 × 加分权重。绩点折百分制时先除以满绩点再乘 100。',
  threshold:'任选组内满足一条即可，其余条件逐条核对。排名前 10% 请选择排名比例、至多、10。',
  claim:'提交、补交和复核中的成果计入预测。预估分乘以三个系数，未填按 1。核准后直接用校方实分。',
  studySnapshot:'保存当前筛选范围、规则、课程、成果、资格和计算结果。旧方案保留保存时的内容。'
}
const identity = (d:Data) => [d.term,d.code || d.name,d.attempt || '1'].join('|')
const numeric=['credit','gpa','attempt','total','place','target','current','value','level','author','role','weight','bonusWeight','pass','scale','cap','remaining','graduate','official']
const summary=(d:Data,key:string)=>Object.entries(fields[key]).filter(([k])=>d[k]!==undefined&&d[k]!=='').map(([k,v])=>v+' '+d[k]).join('　')

function Overview({result,rule}:{result:Data,rule:Data}) {
  const {base,scenarios,goal} = result
  return <>
    <section className="st-hero">
      {Object.entries({'累计绩点':base.gpa,'加权均分':base.avg,'已修学分':base.earned,'核准综合分':scenarios[0].metrics.综合分,'资格测算':scenarios[0].check.state}).map(([k,v])=>
        <div key={k}>{k}<strong>{v ?? '待补成绩'}</strong></div>)}
    </section>
    <p>计绩学分 {base.credits}　绩点积 {base.quality}　加权总分 {base.weighted}　·　重修{rule.repeat}　·　{rule.scale} 分制</p>
    {goal.required!=null && <p className="st-goal">目标 {rule.target}，剩余 {rule.remaining} 学分平均需要 {goal.required}。{goal.over?'超出满绩点，':''}累计上限 {goal.ceiling}</p>}
    <div className="st-scroll"><table><thead><tr><th>方案</th><th>绩点</th><th>均分</th><th>计绩学分</th><th>毕业缺口</th><th>加分</th><th>总分</th><th>资格</th><th>与校方分差</th></tr></thead>
      <tbody>{scenarios.map((s:Data)=><tr key={s.label}><th>{s.label}</th><td>{s.metrics.绩点??'—'}</td><td>{s.metrics.均分??'—'}</td><td>{s.load??'—'}</td><td>{rule.graduate?s.gap:'待设'}</td>
        <td>{s.metrics.加分}</td><td>{s.metrics.综合分??'—'}</td><td>{s.check.state}</td>
        <td>{rule.official && s.metrics.综合分!=null?(s.metrics.综合分-Number(rule.official)).toFixed(2):'—'}</td></tr>)}</tbody>
    </table></div>
    <details><summary>核对计分依据与扣减明细</summary>
      <p>{rule.policy || '待填写政策依据'} · {rule.batch || '全部批次'} · 校方结论 {rule.conclusion||'待登记'}</p>
      {scenarios.map((s:Data)=><p key={s.label}>{s.label}　{s.notes.join('，') || '暂无加分'}　{(s.academic??s.metrics.均分??'待补学业分')} × {rule.weight}% ＋ {s.metrics.加分} × {rule.bonusWeight??100}%</p>)}
    </details>
  </>
}

export default function Study() {
  const [params,setParams] = useSearchParams()
  const kind = Object.hasOwnProperty.call(tabs,params.get('tab')||'')?params.get('tab')!:'course'
  const [records,setRecords] = useState<Row[]>([])
  const [term,setTerm] = useState('')
  const [category,setCategory] = useState('')
  const [draft,setDraft] = useState<Data|null>(null)
  const [editing,setEditing] = useState<Row>()
  const [preview,setPreview] = useState<Data[]>([])
  const [error,setError] = useState('')
  const [result,setResult] = useState<Data>()
  const [busy,setBusy] = useState(false)
  const toast=useToast()
  const reload=()=>listGrowth().then(setRecords)
  useEffect(()=>{
    let active=true
    listGrowth().then(items=>{
      if(!active)return
      setRecords(items)
      const source=items.find(r=>r.kind==='achievement'&&r.id===Number(params.get('achievement')))
      const existing=items.find(r=>r.kind===kind&&r.id===Number(params.get('id')))
      if(existing)begin(existing)
      else if(kind==='claim'&&source){
        setEditing(undefined)
        setDraft({state:'草稿',batch:items.find(r=>r.kind==='studyRule')?.data.batch,...fromAchievement(source)})
      }
    }).catch(e=>toast.push(e.message,'err'))
    return ()=>{active=false}
  },[params])
  function fromAchievement(r:Row){
    return {name:r.title,achievementId:r.id,source:r.title,certificate:r.data.certificate||'',category:r.data.category||'',
      files:r.data.files||[],work:'成果 '+r.id,achievementRevision:r.revision}
  }
  const byKind=(key:string)=>records.filter(r=>r.kind===key)
  const courses=byKind('course')
  const visible=courses.filter(r=>(!term||r.data.term===term)&&(!category||r.data.category===category))
  const rows=kind==='course'?visible:byKind(kind)
  const ruleRow=byKind('studyRule')[0]
  const rule:Data={...defaults,...ruleRow?.data}
  // 保存来源修订号。新录入成绩、切换条款后仍能分辨旧快照。
  const revisions=records.filter(r=>['course','rank','studyRule','policy','claim','threshold','candidate'].includes(r.kind))
    .map(r=>r.id+'@'+r.revision).join(',')
  // 快速切换筛选项时只接受最后一次返回，防止上个范围的结果混进快照。
  const payload={term,category,rule,course:visible.map(r=>r.data),rank:byKind('rank').map(r=>r.data),
    claim:byKind('claim').map(r=>r.data),threshold:byKind('threshold').map(r=>r.data),candidate:byKind('candidate').map(r=>r.data)}
  useEffect(()=>{
    let active=true
    setResult(undefined)
    setError('')
    try { requireCurrentPolicies(records) } catch(e:any) {setError(e.message);return}
    api('/api/study/calculate',{body:payload}).then(r=>{if(active)setResult(r)}).catch(e=>{if(active)setError(e.message)})
    return ()=>{active=false}
  },[records,term,category])

  function begin(row?:Row) {
    setEditing(row)
    const date=new Date().toLocaleDateString('sv-SE')
    const values:Data={rank:{scope:'专业',date},threshold:{metric:'手填',op:'至少'},studyRule:defaults,
      claim:{state:'草稿',batch:rule.batch},studySnapshot:{date,name:'推免测算 '+date}}
    setDraft(kind==="studyRule"?rule:row?.data??values[kind]??{})
  }
  async function run(fn:()=>Promise<unknown>){
    setBusy(true)
    try {await fn();setDraft(null);setPreview([]);await reload();toast.push('记录已更新','ok')}
    catch(e:any){toast.push(e.message,'err')}
    finally {setBusy(false)}
  }

  function save(){
    if(!draft)return
    run(async()=>{
      const required:Record<string,string[]>={course:['name','term','credit','score'],candidate:['name','credit','score'],rank:['date','place','total'],
        threshold:['name','target'],claim:['name','batch'],studyRule:['scale','weight','bonusWeight','pass'],studySnapshot:['name','date']}
      for(const k of required[kind])if(!String(draft[k]??'').trim())throw new Error('请填写'+fields[kind][k])
      let data=draft
      if(kind==='course'&&courses.some(r=>r.id!==editing?.id&&identity(r.data)===identity(draft)))throw new Error('课程已存在，请修改原成绩或填写新的修读次数')
      if(kind==='studySnapshot'){
        if(!result)throw new Error('请先完成测算')
        data={...draft,result,payload,revisions}
      }
      if(kind==='claim'){
        if(draft.achievementId&&rows.some(r=>r.id!==editing?.id&&r.data.batch===draft.batch&&r.data.achievementId===draft.achievementId))throw new Error('该批次已有这项成果，请在原记录上补交或复核')
        if(['核准','提交','补交','复核','假设'].includes(draft.state)&&!draft.value)throw new Error('请填写分数')
        if(['核准','提交','补交'].includes(draft.state)&&!draft.source&&!draft.certificate)throw new Error('请补充证明材料或证书编号')
        if(draft.certificate&&rows.some(r=>r.id!==editing?.id&&r.data.batch===draft.batch&&r.data.certificate?.trim().toLowerCase()===draft.certificate.trim().toLowerCase()))throw new Error('同批证书重复，请修改原记录')
        if(editing){
          const {history=[],...old}=editing.data
          data={...draft,history:[...history,{...old,at:editing.updated_at}]}
        }
      }
      await saveGrowth(kind,data.name||(kind==='rank'?data.scope+' · '+data.date:tabs[kind]),data,editing)
    })
  }
  // 重导时按学期、课程和次数对照原记录，逐项确认覆盖。
  function compare(imported:Data[]){
    setPreview(imported.map(d=>{
      const existing=courses.find(r=>identity(r.data)===identity(d))
      const before=existing?.data
      const changes=Object.keys(course).filter(k=>k!=='source'&&d[k]&&before?.[k]!==d[k])
      return {data:d,existing,selected:!existing&&!d.ocr&&!!d.credit&&!!d.score,note:existing?
        changes.map(k=>fields.course[k]+' '+(before?.[k]||'空')+' → '+d[k]).join('，')||'重复':'新增'}
    }))
  }
  function commitImport(){
    run(async()=>{
      const seen=new Set<string>()
      const items=preview.filter(p=>p.selected).map(({data,existing})=>{
        const id=identity(data)
        if(seen.has(id))throw new Error('本批存在重复课程：'+data.name)
        seen.add(id)
        const merged={...existing?.data,...Object.fromEntries(Object.entries(data).filter(([,v])=>v!==''))}
        if(existing&&merged.score!==existing.data.score&&!data.gpa)merged.gpa=''
        for(const k of ['term','name','credit','score'])if(!merged[k])throw new Error((merged.name||'课程')+' 缺少'+fields.course[k])
        return {kind:'course',title:merged.name,data:merged,id:existing?.id,revision:existing?.revision}
      })
      if(!items.length)throw new Error('请勾选要写入的课程')
      await batchGrowth(items)
    })
  }
  const readonly=kind==='studySnapshot'&&!!editing
  const setField=(key:string,value:string)=>setDraft({...draft,[key]:value})
  return <div className="main-inner study-page">
    <div className="page-head"><div><h1>学业与推免测算</h1><div className="page-desc">{term||'全部学期'} · {category||'全部课程'} · {rule.batch||'全部申报批次'}</div></div>
      <div className="page-actions"><Link className="btn" to="/growth?tab=policy">学校政策</Link><Link className="btn" to="/growth?tab=coach">AI 助手</Link><button className="btn" onClick={()=>setParams({tab:'studySnapshot'})}>方案对比</button></div>
    </div>
    {error&&<p role="alert" className="st-goal">{error}</p>}
    {result&&<Overview result={result} rule={rule}/>}
    <nav className="st-tabs">{Object.entries(tabs).map(([k,v])=><button key={k} aria-current={kind===k?'page':undefined} onClick={()=>{setParams({tab:k});setPreview([])}}>{v}</button>)}</nav>
    <div className="st-toolbar"><p>{hints[kind]}</p>
      <button className="btn primary" disabled={kind==='studySnapshot'&&!result} onClick={()=>begin(kind==='studyRule'?ruleRow:undefined)}>{kind==='studyRule'?'配置规则':kind==='studySnapshot'?'保存当前方案':'新增记录'}</button>
    </div>
    {kind==='course'&&<>
      <div className="st-toolbar">
        <div>{[['term','全部学期'],['category','全部类别']].map(([k,label])=><select key={k} aria-label={label} value={k==='term'?term:category} onChange={e=>(k==='term'?setTerm:setCategory)(e.target.value)}>
          <option value="">{label}</option>{Array.from(new Set(courses.map(r=>r.data[k]).filter(Boolean))).sort().map(v=><option key={v}>{v}</option>)}
        </select>)}</div>
        <GrowthImport fields={course} onRows={compare}/>
      </div>
      {result?.terms.map((t:Data)=><div className="st-trend" key={t.name}><span>{t.name}</span><meter min="0" max={rule.scale} value={t.gpa??0}/>绩点 {t.gpa??'—'}　均分 {t.avg??'—'}</div>)}
    </>}
    {kind==='rank'&&result?.history.map((h:Data,i:number)=><div key={i} className="st-trend"><span>{h.scope} · {h.date}</span><meter max="100" value={h.percent??0}/>{h.percent==null?'并列待核对':'前 '+h.percent+'%'}</div>)}
    {!rows.length&&<p className="st-empty">{kind==='rank'?'请补录官方排名':kind==='studyRule'?summary(defaults,kind):'暂无记录，可从上方新增。'}</p>}
    {rows.map((r,i)=>{
      const line=result?.base.details[i]
      const d=r.data
      return <article key={r.id}>
        <div><strong>{r.title}</strong><p>{summary(d,kind)}</p>
          {kind==='course'&&line&&<b>{line.reason||'绩点 '+line.gpa+' · 绩点积 '+line.points}</b>}
          {kind==='course'&&d.materialId&&<a download href={fileUrl('/api/materials/'+d.materialId+'/file?version='+d.versionId)}> 下载原成绩单</a>}
          {d.policyId&&<Link to={'/growth?tab=policy&id='+d.policyId}> 查看条款</Link>}
          {d.achievementId&&<Link to={'/projects?id='+d.achievementId}> 回查成果</Link>}
          {kind==='threshold'&&result?.scenarios.map((s:Data)=>{
            const c=s.check.items[i]
            return c&&<b key={s.label}>{s.label} {c.status} · 当前 {c.current??'待补'} · 差 {c.gap??'—'}　</b>
          })}
          {kind==='claim'&&d.history?.length>0&&<details><summary>历史申报</summary>{d.history.map((h:Data,j:number)=><p key={j}>{h.at} · {summary(h,'claim')}</p>)}</details>}
          {kind==='studySnapshot'&&<>
            {d.revisions!==revisions&&<b>来源记录有变，待重新测算</b>}
            <p>{d.payload.term||'全部学期'} · {d.payload.category||'全部课程'} · {d.payload.rule.batch||'全部批次'}</p>
            <p>{d.result.scenarios.map((s:Data)=>s.label+' '+(s.metrics.综合分??'—')+' · '+s.check.state).join('　')}</p>
          </>}
        </div>
        <Link className="btn" to={'/growth?tab=coach&select='+r.id}>问 AI</Link><button className="btn" onClick={()=>begin(r)}>{kind==='studySnapshot'?'查看':'编辑'}</button>
      </article>
    })}

    <Modal open={!!draft} title={tabs[kind]} wide onClose={()=>setDraft(null)} footer={<>
      {editing&&<button className="btn" disabled={busy} onClick={()=>{if(confirm('确认删除这条记录？'))run(()=>deleteGrowth(editing))}}>删除</button>}
      <button className="btn" onClick={()=>setDraft(null)}>关闭</button>
      {!readonly&&<button className="btn primary" disabled={busy} onClick={save}>保存</button>}
    </>}>
      {draft&&(readonly?<div className="study-page">
        <Overview rule={draft.payload.rule} result={draft.result}/>
        <p>{summary(draft.payload.rule,'studyRule')}</p>
        {['course','candidate','rank','threshold','claim'].map(k=><details key={k}><summary>{tabs[k]}</summary>{draft.payload[k].map((v:Data,i:number)=><p key={i}>{summary(v,k)}</p>)}</details>)}
      </div>:<>
        <p>{hints[kind]}</p>
        {['studyRule','threshold'].includes(kind)&&<select aria-label="引用政策" value={byKind('policy').some(p=>p.id===draft.policyId&&p.revision===draft.policyRevision)?draft.policyId:''} onChange={e=>{
          const p=byKind('policy').find(r=>String(r.id)===e.target.value)
          setDraft({...draft,policyId:p?.id,policyRevision:p?.revision,
            [kind==='threshold'?'source':'policy']:p?[p.title,p.data.source,p.data.clause].filter(Boolean).join(' · '):''})
        }}><option value="">手动填写政策依据</option><option value="manual">取消原条款关联</option>{byKind('policy').filter(p=>p.data.active).map(p=>
          <option key={p.id} value={p.id}>{[p.data.school,p.data.college,p.data.year,p.title].filter(Boolean).join(' · ')}</option>)}</select>}
        {kind==='claim'&&<select aria-label="选取成果" value="" onChange={e=>{
          const r=byKind('achievement').find(r=>String(r.id)===e.target.value)
          if(r)setDraft({...draft,...fromAchievement(r)})
        }}><option value="">从成果中心选择</option>{byKind('achievement').map(r=><option value={r.id} key={r.id}>{r.title}</option>)}</select>}
        <div className="st-grid">{Object.entries(fields[kind]).map(([k,label])=><label key={k}>{label}
          {choices[k]?<select value={draft[k]??choices[k][0]} onChange={e=>setField(k,e.target.value)}>
            {choices[k].map(v=><option key={v}>{v}</option>)}</select>:
          <input type={numeric.includes(k)?'number':['date','deadline'].includes(k)?'date':'text'} step="any" value={draft[k]??''}
            placeholder={k==='mapping'?'例如 90=4,80=3,70=2,60=1,0=0':k==='caps'?'例如 竞赛=6,科研=5':''} onChange={e=>setField(k,e.target.value)}/>}
        </label>)}</div>
      </>)}
    </Modal>
    <Modal open={preview.length>0} title="逐行核对成绩" wide onClose={()=>setPreview([])} footer={<button className="btn primary" disabled={busy} onClick={commitImport}>写入选中课程</button>}>
      {preview.map(({data,selected,note},i)=><details key={i} open={!data.credit||!data.score}>
        <summary><input type="checkbox" checked={selected} onChange={e=>setPreview(preview.map((p,j)=>i===j?{...p,selected:e.target.checked}:p))}/>
          {data.name} · {note} · {data.source} {!data.credit&&'请补学分'} {data.score==='通过'&&'仅计毕业学分'} {data.code&&courses.some(r=>r.data.code===data.code)&&'同代码课程，核对重修次数'}</summary>
        <div className="st-grid">{Object.entries(course).map(([k,label])=><label key={k}>{label}<input value={data[k]||''} onChange={e=>{
          const next={...data,[k]:e.target.value}
          const existing=courses.find(r=>identity(r.data)===identity(next))
          setPreview(preview.map((p,j)=>j===i?{...p,data:next,existing,note:existing?'更新原记录':'新增'}:p))
        }}/></label>)}</div>
      </details>)}
    </Modal>
  </div>
}

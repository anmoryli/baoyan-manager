import type { GrowthRecord } from './growth'
export type Row = Record<string,string>
export const fields: Row = {
  name:'竞赛名称', category:'类别', level:'级别', track:'赛道', group:'组别', code:'官方编号',
  serial:'序号', organizer:'主办方', scope:'适用范围', subject:'学科', grade:'年级', alias:'别名', note:'备注',
  notice:'报名通知', deadline:'报名截止日期', requirement:'参赛条件',
}
export const metadata: Row = { issuer:'发布单位', audience:'适用学院或专业', year:'目录年度', edition:'修订批次' }

const clean = (value?:string)=>(value||'').normalize('NFKC').toLowerCase().replace(/\s/g,'')
export function identity(r:Row) {
  return JSON.stringify([r.code?'编号':'名称',clean(r.code||r.name),clean(r.track),clean(r.group)])
}
export const version = (r:Row)=>Object.keys(metadata).map(k=>r[k]).join(' · ')

// 先匹配编号，再比较业务字段。同名异组分开，找不到的旧条目交给学生决定是否停用。
export function compare(rows:Row[], records:GrowthRecord[], meta:Row) {
  const prior=records.filter(r=>r.data.active && r.data.issuer===meta.issuer && r.data.audience===meta.audience)
  const oldByKey=new Map(prior.map(r=>[identity(r.data),r]))
  const seen=new Set<string>()
  const matches=rows.map((row,index)=>{
    const key=identity(row)
    const old=oldByKey.get(key)
    const same=old && Object.keys(fields).every(k=>clean(row[k])===clean(old.data[k]) ||
      (k==='alias'&&!row[k])) && version(meta)===version(old.data)
    const problem=!row.name?.trim()?'缺名称':!row.category?.trim()&&!row.level?.trim()?'缺认定类别或级别':row.ocr==='1'?'请复核扫描件':''
    const status=problem?'待核对':seen.has(key)||same?'重复':old?'更新':'新增'
    if (!problem) seen.add(key)
    return {row,index,old,status,problem}
  })
  const present=new Set(rows.map(identity))
  return {matches,missing:prior.filter(r=>!present.has(identity(r.data)))}
}

// 导出 CSV 前把公式前缀转为文本，保留原表出处。
export function exportProblems(rows:Row[]) {
  const header={...fields,source:'出处',reason:'原因'}
  const quote=(s='')=>'"'+s.replace(/^(\s*[=+@-])/,"'$1").replace(/"/g,'""')+'"'
  const csv=[Object.values(header),...rows.map(r=>Object.keys(header).map(k=>r[k]))].map(r=>r.map(quote).join(',')).join('\r\n')
  const anchor=document.createElement('a')
  anchor.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}))
  anchor.download='竞赛清单待核对.csv'
  anchor.click()
  setTimeout(()=>URL.revokeObjectURL(anchor.href),1000)
}

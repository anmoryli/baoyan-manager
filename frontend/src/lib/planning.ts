import { GrowthRecord } from './growth'

// 日期按电脑所在时区显示，跨日差用日历日期计算。
export function today() {
  const now = new Date()
  return [now.getFullYear(), now.getMonth()+1, now.getDate()].map(n=>String(n).padStart(2,'0')).join('-')
}
export function currentTerm(date=today()) {
  const month = Number(date.slice(5,7))
  return String(Number(date.slice(0,4)) - Number(month === 1)) + (month >= 8 || month === 1 ? ' 秋' : ' 春')
}

export const labels:Record<string,string> = {
  policy:'政策', goal:'学期目标', semester:'复盘', course:'课程', rank:'排名', studyRule:'计分规则',
  threshold:'资格条件', claim:'认定', candidate:'选课', studySnapshot:'测算方案', catalog:'竞赛清单',
  project:'经历', projectEntry:'过程', achievement:'成果', resume:'简历', event:'申请日程',
}
export function sourceLink(row:GrowthRecord) {
  if (row.kind==='policy') return '/growth?tab=policy&id='+row.id
  if (row.kind==='goal'||row.kind==='semester') return '/growth?tab=plan&id='+row.id
  if (row.kind==='catalog') return '/catalog'
  if (row.kind==='event') return '/schedule?event='+row.id
  if (['project','projectEntry','achievement','resume'].includes(row.kind)) return '/projects?id='+(row.data.projectId||row.id)
  return '/study?tab='+row.kind
}

export function agenda(rows:GrowthRecord[]) {
  const result = new Map<string,{row:GrowthRecord,title:string,due:string}>()
  for (const row of rows) {
    const d=row.data
    if (d.done) continue
    const list=Array.isArray(d.deadlines)?[...d.deadlines]:[]
    const date=d.due || (row.kind==='threshold'?d.deadline:'')
    if(date) list.push({due:date,title:''})
    if(row.kind==='semester' && d.review && !d.summary) list.push({due:d.review,title:'学期复盘'})
    for (const entry of list) {
      if(!entry?.due) continue
      const title=[row.title,entry.title].filter(Boolean).join(' · ')
      result.set([row.kind,row.id,title,entry.due].join('|'),{row,title,due:entry.due})
    }
  }
  return [...result.values()].sort((a,b)=>a.due.localeCompare(b.due))
}

export function studyInput(rows:GrowthRecord[]) {
  const data=(kind:string)=>rows.filter(r=>r.kind===kind).map(r=>r.data)
  return {rule:{repeat:'待核对',...data('studyRule')[0]}, course:data('course'), rank:data('rank'), claim:data('claim'), threshold:data('threshold'), candidate:data('candidate')}
}


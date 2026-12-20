// 业务规则：日期按本地墙上时间记录，拆到分钟后再求并集，重复签到只算一次。
export type Fields = Record<string, string>

function minute(value: string) {
  const t = Date.parse(value + 'Z') / 60000
  if (!Number.isFinite(t)) throw Error('请检查签到、签退与休息时间')
  return t
}

export function workTime(rows: Fields[]) {
  let missing = 0, elapsed = 0, overlap = 0
  const spans: number[][] = []
  for (const r of rows) {
    if (!r.签到 || !r.签退) { missing++; continue }
    const start = minute(r.签到), end = minute(r.签退)
    if (end <= start) throw Error('签退时间应晚于签到')
    if (r.休息开始 || r.休息结束) {
      const a = minute(r.休息开始), b = minute(r.休息结束)
      if (a < start || b <= a || b > end) throw Error('请检查休息时段是否落在签到和签退之间')
      spans.push([start,a],[b,end])
    } else spans.push([start,end])
  }
  let last = -Infinity
  const days: Record<string, number> = {}
  for (const [start,end] of spans.sort((a,b)=>a[0]-b[0])) {
    let from = Math.min(end, Math.max(start,last))
    overlap += from-start
    elapsed += end-from
    last = Math.max(last,end)
    // 跨午夜时在当天零点切开，便于逐日核对。
    while (from < end) {
      const until = Math.min(end, (Math.floor(from/1440)+1)*1440)
      const day = new Date(from*60000).toISOString().slice(0,10)
      days[day] = (days[day] || 0) + until-from
      from = until
    }
  }
  return {elapsed,overlap,missing,days}
}

export function examChoice(rows: Fields[], date: string, latest: boolean) {
  return rows.filter(r=>r.成绩 && r.考试日期 && r.考试日期<=date && (!r.有效期至 || r.有效期至>=date))
    .sort((a,b)=> (latest ? 0 : Number(b.成绩)-Number(a.成绩)) || b.考试日期.localeCompare(a.考试日期))[0]
}

// 阶段结束时移除关联提醒，保留原始日期方便复盘。
export function deadlines(f: Fields, state: string) {
  if (['取消','中止','退赛','未晋级','归档','完成','结项','已结题','已提交','已授权','已发表','已录用','退稿','已获批','已离岗','已交接','核准'].includes(state)) return []
  const result: {title:string,due:string}[] = []
  function add(title:string, key:string) {
    if(f[key]) result.push({title,due:f[key]})
  }
  if (!f.报名回执) {
    add('校内选拔','校内选拔日期')
    add('报名截止','官方报名截止')
  }
  if (!f.导师回复) add('联系导师','下次跟进')
  if (['已立项','执行中'].includes(state)) {
    add('走访','走访日期')
    add('结项','结项日期')
  }
  if (f.奖项 && !f.证书编号) add('补齐证书', '申报截止')
  add('认定申报','申报截止')
  add('考试','考试日期提醒')
  add('下一步','截止日期')
  return result
}

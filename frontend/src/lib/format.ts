export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' ')
}

const WEEK = ['日', '一', '二', '三', '四', '五', '六']

export function todayStr(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function parseDate(s?: string | null): Date | null {
  if (!s) return null
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/)
  if (!m) return null
  return new Date(+m[1], +m[2] - 1, +m[3], m[4] ? +m[4] : 0, m[5] ? +m[5] : 0)
}

export function fmtDate(s?: string | null): string {
  const d = parseDate(s)
  if (!d) return '官网未注明'
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

export function fmtDateFull(s?: string | null): string {
  const d = parseDate(s)
  if (!d) return '官网未注明'
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
}

export function fmtDateTime(s?: string | null): string {
  const d = parseDate(s)
  if (!d) return '未注明'
  const hm = s && s.length > 10 ? ` ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : ''
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日${hm}`
}

export function fmtShort(s?: string | null): string {
  const d = parseDate(s)
  if (!d) return '—'
  return `${d.getMonth() + 1}/${d.getDate()}`
}

export function weekday(s?: string | null): string {
  const d = parseDate(s)
  return d ? `周${WEEK[d.getDay()]}` : ''
}

export function daysLeft(s?: string | null): number | null {
  const d = parseDate(s)
  if (!d) return null
  const t = new Date()
  const a = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const b = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime()
  return Math.round((a - b) / 86400000)
}

export function friendlyDay(s?: string | null): string {
  const n = daysLeft(s)
  if (n === null) return '未注明'
  if (n === 0) return '今天'
  if (n === 1) return '明天'
  if (n === 2) return '后天'
  if (n > 0 && n < 7) return `周${WEEK[parseDate(s)!.getDay()]}`
  return fmtDate(s)
}

export function countdown(s?: string | null): { text: string; tone: 'err' | 'warn' | 'ok' | 'dim' } {
  const n = daysLeft(s)
  if (n === null) return { text: '未注明', tone: 'dim' }
  if (n < 0) return { text: `已过 ${-n} 天`, tone: 'dim' }
  if (n === 0) return { text: '今天截止', tone: 'err' }
  if (n <= 3) return { text: `剩 ${n} 天`, tone: 'err' }
  if (n <= 7) return { text: `剩 ${n} 天`, tone: 'warn' }
  return { text: `剩 ${n} 天`, tone: 'ok' }
}

export function fmtSize(n?: number | null): string {
  if (n === null || n === undefined) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1048576).toFixed(1)} MB`
}

export function fmtAgo(s?: string | null): string {
  if (!s) return '从未'
  const d = new Date(s)
  if (isNaN(d.getTime())) return s
  const sec = Math.round((Date.now() - d.getTime()) / 1000)
  if (sec < 60) return '刚刚'
  if (sec < 3600) return `${Math.floor(sec / 60)} 分钟前`
  if (sec < 86400) return `${Math.floor(sec / 3600)} 小时前`
  if (sec < 86400 * 30) return `${Math.floor(sec / 86400)} 天前`
  return fmtDateFull(s)
}

export function fmtDuration(ms?: number): string {
  if (ms === undefined || ms === null) return ''
  if (ms < 1000) return `${ms} 毫秒`
  return `${(ms / 1000).toFixed(1)} 秒`
}

export function toLocalInput(s?: string | null): string {
  const d = parseDate(s)
  if (!d) return ''
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

export function extKind(ext?: string): 'pdf' | 'docx' | 'img' | '' {
  const e = (ext || '').toLowerCase()
  if (e === '.pdf') return 'pdf'
  if (e === '.docx') return 'docx'
  if (['.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'].includes(e)) return 'img'
  return ''
}

export function pick<T, K extends keyof T>(obj: T, keys: K[]): Partial<T> {
  const out: any = {}
  for (const k of keys) if (obj[k] !== undefined) out[k] = obj[k]
  return out
}

export function uid(): string {
  return Math.random().toString(36).slice(2, 10)
}

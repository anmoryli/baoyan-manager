// 与本机 Flask 后端通信：统一带上本机令牌、统一处理错误。
const params = new URLSearchParams(location.search)
export const TOKEN = params.get('token') || sessionStorage.getItem('byq_token') || ''
if (TOKEN) sessionStorage.setItem('byq_token', TOKEN)

export class ApiError extends Error {
  status: number
  data: any
  constructor(message: string, status: number, data: any) {
    super(message)
    this.status = status
    this.data = data
  }
}

type Opts = {
  method?: string
  body?: any
  query?: Record<string, any>
  signal?: AbortSignal
}

function qs(query?: Record<string, any>): string {
  if (!query) return ''
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '' || v === false) continue
    p.set(k, String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (TOKEN) headers['X-Byq-Token'] = TOKEN
  let body: any = opts.body
  if (body !== undefined && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }
  let res: Response
  try {
    res = await fetch(path + qs(opts.query), { method: opts.method || (body !== undefined ? 'POST' : 'GET'), headers, body, signal: opts.signal })
  } catch (e: any) {
    if (e?.name === 'AbortError') throw e
    throw new ApiError('无法连接本机服务，请稍后重试', 0, null)
  }
  let data: any = {}
  try {
    data = await res.json()
  } catch {
    data = {}
  }
  if (!res.ok || data.ok === false) {
    throw new ApiError(data.error || `请求失败（${res.status}）`, res.status, data)
  }
  return data as T
}

export function fileUrl(path: string): string {
  if (!TOKEN) return path
  return path + (path.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(TOKEN)
}

export async function fetchBuffer(path: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  const headers: Record<string, string> = {}
  if (TOKEN) headers['X-Byq-Token'] = TOKEN
  const res = await fetch(fileUrl(path), { headers, signal })
  if (!res.ok) throw new ApiError(`文件读取失败（${res.status}）`, res.status, null)
  return res.arrayBuffer()
}

export function upload<T = any>(path: string, form: FormData, signal?: AbortSignal): Promise<T> {
  return api<T>(path, { method: 'POST', body: form, signal })
}

export type SseHandlers = {
  onEvent: (type: string, data: any) => void
  onError?: (err: any) => void
  onOpen?: () => void
}

/** 订阅运行事件流。EventSource 断线后自动带 Last-Event-ID 重连，后端按序号续传。 */
export function subscribe(path: string, h: SseHandlers): () => void {
  const es = new EventSource(fileUrl(path))
  const types = ['run_start', 'phase', 'tool_start', 'tool_progress', 'tool_done', 'tool_error', 'tool_cancelled', 'token', 'answer_reset', 'recommendations', 'error', 'run_done']
  es.onopen = () => h.onOpen?.()
  for (const t of types) {
    es.addEventListener(t, (ev: MessageEvent) => {
      try {
        h.onEvent(t, JSON.parse(ev.data))
      } catch {
        h.onEvent(t, {})
      }
    })
  }
  es.onerror = (e) => h.onError?.(e)
  return () => es.close()
}

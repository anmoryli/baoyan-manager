import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowDown, CheckCircle2, ChevronDown, ChevronRight, CircleHelp, Compass, ExternalLink, HelpCircle, Loader2, MessageSquare, Play, RotateCcw, Settings, Square, Unplug, XCircle } from 'lucide-react'
import { api, fileUrl, subscribe } from '../lib/api'
import { useApp } from '../state'
import { usePanel } from '../components/PdfViewer'
import { openExternal } from '../lib/bridge'
import type { AiRun, Recommendation, ToolEvent } from '../lib/types'
import { cx, fmtAgo, fmtDateTime, fmtDuration } from '../lib/format'
import { Callout, Empty, Loading, Tag, useToast } from '../components/ui'

type Live = {
  runId: string
  kind: string
  question: string
  answer: string
  tools: ToolEvent[]
  recs: Recommendation[]
  status: 'running' | 'done' | 'failed' | 'cancelled'
  error: string
  phase: string
  lastSeq: number
  createdAt?: string
}

const EMPTY: Live = { runId: '', kind: '', question: '', answer: '', tools: [], recs: [], status: 'done', error: '', phase: '', lastSeq: 0 }

/** 把一条流事件应用到运行状态上（实时与历史回放共用）。 */
function applyEvent(s: Live, type: string, d: any): Live {
  const next = { ...s, lastSeq: Math.max(s.lastSeq, d.seq || 0) }
  switch (type) {
    case 'run_start':
      next.status = 'running'
      next.kind = d.kind || next.kind
      break
    case 'phase':
      next.phase = d.label || ''
      break
    case 'tool_start':
      next.tools = [...next.tools, { tool_call_id: d.tool_call_id, name: d.name, title: d.title, args: d.args, status: 'running', expanded: true }]
      break
    case 'tool_progress':
      next.tools = next.tools.map((t) => (t.tool_call_id === d.tool_call_id ? { ...t, progress: d.message } : t))
      break
    case 'tool_done':
      next.tools = next.tools.map((t) => (t.tool_call_id === d.tool_call_id ? { ...t, status: 'done', summary: d.summary, sources: d.sources, elapsed_ms: d.elapsed_ms, progress: undefined } : t))
      break
    case 'tool_error':
      next.tools = next.tools.map((t) => (t.tool_call_id === d.tool_call_id ? { ...t, status: 'error', error: d.message, elapsed_ms: d.elapsed_ms, progress: undefined } : t))
      break
    case 'tool_cancelled':
      next.tools = next.tools.map((t) => (t.tool_call_id === d.tool_call_id ? { ...t, status: 'cancelled', error: d.message, elapsed_ms: d.elapsed_ms, progress: undefined } : t))
      break
    case 'token':
      next.answer += d.delta || ''
      break
    case 'answer_reset':
      next.answer = ''
      break
    case 'recommendations':
      next.recs = d.items || []
      break
    case 'error':
      next.error = d.message || ''
      break
    case 'run_done':
      next.status = d.status === 'done' ? 'done' : d.status === 'cancelled' ? 'cancelled' : 'failed'
      if (d.error) next.error = d.error
      next.phase = ''
      break
  }
  return next
}

function renderAnswer(text: string): React.ReactNode {
  const lines = text.split('\n')
  return lines.map((ln, i) => {
    const bold = (s: string) => {
      const parts = s.split(/(\*\*[^*]+\*\*)/g)
      return parts.map((p, j) => (p.startsWith('**') && p.endsWith('**') ? <b key={j}>{p.slice(2, -2)}</b> : <React.Fragment key={j}>{p}</React.Fragment>))
    }
    const m = ln.match(/^\s*(?:[-*•]|\d+[.、])\s+(.*)$/)
    if (m) {
      return (
        <div key={i} style={{ display: 'flex', gap: 8, paddingLeft: 4 }}>
          <span className="dim">•</span>
          <span>{bold(m[1])}</span>
        </div>
      )
    }
    if (/^\s*#{1,4}\s+/.test(ln)) {
      return (
        <div key={i} style={{ fontWeight: 700, marginTop: 6 }}>
          {bold(ln.replace(/^\s*#{1,4}\s+/, ''))}
        </div>
      )
    }
    return (
      <div key={i} style={{ minHeight: ln.trim() ? undefined : 8 }}>
        {bold(ln)}
      </div>
    )
  })
}

export default function AiAdvisor() {
  const { ai, refreshAi, refreshHome } = useApp()
  const { open, close, panel } = usePanel()
  const toast = useToast()
  const nav = useNavigate()
  const [live, setLive] = useState<Live>(EMPTY)
  const [history, setHistory] = useState<AiRun[]>([])
  const [input, setInput] = useState('')
  const [starting, setStarting] = useState(false)
  const [connected, setConnected] = useState(false)
  const [toolsVer, setToolsVer] = useState(0)
  const unsub = useRef<(() => void) | null>(null)
  const selection = useRef(0)
  const liveRef = useRef<Live>(live)
  liveRef.current = live
  const chatRef = useRef<HTMLDivElement>(null)
  const [chatPinned, setChatPinned] = useState(true)

  const [historyPage, setHistoryPage] = useState(1)
  const [historyCount, setHistoryCount] = useState(0)
  const loadHistory = useCallback(async () => {
    try {
      const r = await api('/api/ai/runs', { query: { limit: 20, page: historyPage } })
      setHistory(r.items)
      setHistoryCount(r.total ?? r.items.length)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }, [historyPage])
  useEffect(() => { loadHistory() }, [loadHistory])

  useEffect(() => {
    const initial = selection.current
    refreshAi()
    const timer = window.setInterval(refreshAi, 30000)
    api('/api/ai/status').then((r) => {
      if (r.active_run_id && selection.current === initial) openRun(r.active_run_id)
    }).catch(e => toast.push(e.message, 'err'))
    return () => {
      window.clearInterval(timer)
      selection.current++
      unsub.current?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const attach = (runId: string, after: number, resume = false) => {
    unsub.current?.()
    setConnected(true)
    unsub.current = subscribe(`/api/ai/runs/${runId}/stream?after=${after}`, {
      onOpen: () => setConnected(true),
      onEvent: (type, d) => {
        // 自动重连可能重放旧事件，同一段回答只追加一次。
        if (d.seq && d.seq <= liveRef.current.lastSeq) return
        // 用 ref 串行应用事件，保证连续到达的事件不会丢
        const next = applyEvent(liveRef.current, type, d)
        liveRef.current = next
        setLive(next)
        if (type.startsWith('tool_') || type === 'run_done' || type === 'phase') setToolsVer((v) => v + 1)
        if (type === 'run_done') {
          unsub.current?.()
          unsub.current = null
          setConnected(false)
          setHistoryPage(1)
          if (historyPage === 1) loadHistory()
        }
      },
      onError: () => {
        // EventSource 会自动带 Last-Event-ID 重连；这里只在界面提示
        setConnected(false)
      },
    })
    if (!resume) setToolsVer((v) => v + 1)
  }

  const start = async (kind: '定位' | '问答', question?: string) => {
    if (running || starting || !ai.configured) return
    const q = (question ?? input).trim()
    if (kind === '问答' && !q) {
      toast.push('请先输入问题', 'err')
      return
    }
    setStarting(true)
    try {
      const r = await api('/api/ai/runs', { body: { kind, question: q } })
      selection.current++
      setLive(liveRef.current = { ...EMPTY, runId: r.run_id, kind, question: q || '请根据我的档案和本地通知，给出院校定位建议。', status: 'running', createdAt: new Date().toISOString() })
      if (question === undefined) setInput(current => current === input ? '' : current)
      setChatPinned(true)
      attach(r.run_id, 0)
    } catch (e: any) {
      toast.push(e.message || '无法开始', 'err')
      if (e.data?.code === 'ai_not_configured') refreshAi()
    } finally {
      setStarting(false)
    }
  }

  const stop = async () => {
    if (!live.runId) return
    try {
      await api(`/api/ai/runs/${live.runId}/cancel`, { method: 'POST' })
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const retry = async () => {
    if (!live.runId) return
    try {
      const r = await api(`/api/ai/runs/${live.runId}/retry`, { method: 'POST' })
      selection.current++
      setLive(liveRef.current = { ...EMPTY, runId: r.run_id, kind: live.kind, question: live.question, status: 'running', createdAt: new Date().toISOString() })
      setChatPinned(true)
      attach(r.run_id, 0)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }
  const reconnect = () => {
    if (!live.runId) return
    attach(live.runId, liveRef.current.lastSeq, true)
    toast.push(`已从序号 #${liveRef.current.lastSeq} 之后继续接收`)
  }

  const openRun = async (id: string) => {
    const request = ++selection.current
    try {
      const r = await api(`/api/ai/runs/${id}`)
      if (request !== selection.current) return
      unsub.current?.()
      unsub.current = null
      setConnected(false)
      let s: Live = { ...EMPTY, runId: id, kind: r.run.kind, question: r.run.question, createdAt: r.run.created_at }
      for (const e of r.events) s = applyEvent(s, e.type, e.data)
      s.status = r.run.status === 'running' ? 'running' : r.run.status
      if (r.run.error) s.error = r.run.error
      if (!s.recs.length && r.recommendations.length) s.recs = r.recommendations
      setChatPinned(true)
      liveRef.current = s
      setLive(s)
      // 历史快照只包含已经生成的部分，继续订阅剩余回答。
      if (s.status === 'running') attach(id, s.lastSeq, true)
      setToolsVer((v) => v + 1)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  // 回答区自动滚动（用户向上翻阅时保持位置）
  useEffect(() => {
    const el = chatRef.current
    if (el && chatPinned) el.scrollTop = el.scrollHeight
  }, [live, chatPinned])

  // 窗口缩放或多行输入会改变消息区高度。翻看旧消息时保留阅读位置。
  useEffect(() => {
    const el = chatRef.current
    if (!el) return
    const observer = new ResizeObserver(() => {
      if (chatPinned) el.scrollTop = el.scrollHeight
      else if (el.scrollHeight <= el.clientHeight) setChatPinned(true)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [chatPinned])
  const onChatScroll = () => {
    const el = chatRef.current
    if (!el) return
    setChatPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 60)
  }

  // 工具活动面板
  const toolNode = useMemo(
    () => (
      <ToolPanel
        live={live}
        connected={connected}
        onStop={stop}
        onRetry={retry}
        onReconnect={reconnect}
        onToggle={(id) => setLive((s) => ({ ...s, tools: s.tools.map((t) => (t.tool_call_id === id ? { ...t, expanded: !t.expanded } : t)) }))}
      />
    ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [toolsVer, connected, live.runId, live.status, live.tools],
  )
  useEffect(() => {
    if (live.runId && panel?.key === 'ai-tools') open('工具活动', toolNode, 'ai-tools')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [toolNode, panel?.key, open])

  const running = live.status === 'running'
  const createApp = async (rec: Recommendation) => {
    try {
      const r = await api(`/api/ai/recommendations/${rec.id}/create-application`, { method: 'POST' })
      toast.push(r.already ? '已经为这条建议建立过申请' : '已建立申请，材料清单为空，请按原文补充', 'ok')
      refreshHome()
      nav(`/applications/${r.application.id}`)
    } catch (e: any) {
      toast.push(e.message, 'err')
    }
  }

  return (
    <div className="main-inner wide advisor">
      <div className="page-head">
        <div className="grow">
          <h1>AI 定位</h1>
          <div className="page-desc">先读你的档案，再检索本机通知、核对高校原文、逐条比对条件。建议里的“官网明文条件”和“AI 判断”分开标注。</div>
        </div>
        <div className="page-actions">
          {running ? (
            <button className="btn danger" onClick={stop}>
              <Square size={13} /> 停止
            </button>
          ) : (
            live.runId && (
              <button className="btn" onClick={retry}>
                <RotateCcw size={13} /> 重试
              </button>
            )
          )}
          <button className="btn" onClick={() => (live.runId ? open('工具活动', toolNode, 'ai-tools') : undefined)} disabled={!live.runId}>
            工具活动（{live.tools.length}）
          </button>
        </div>
      </div>

      {!ai.configured && (
        <div style={{ marginBottom: 14 }}>
          <Callout tone="warn" icon={<Settings size={16} />}>
            AI 服务暂不可用，请稍后重试。
          </Callout>
        </div>
      )}

      <div className="advisor-body">
        <div className="advisor-history">
          <div className="section-title" style={{ marginTop: 0 }}>历史记录</div>
          {historyCount > 20 && <div className="row wrap">
            <button className="btn sm" disabled={historyPage === 1} onClick={() => setHistoryPage(historyPage - 1)}>上一页</button>
            {historyPage}/{Math.ceil(historyCount / 20)}
            <button className="btn sm" disabled={historyPage * 20 >= historyCount} onClick={() => setHistoryPage(historyPage + 1)}>下一页</button>
          </div>}
          {history.length === 0 ? (
            <div className="small dim">还没有记录</div>
          ) : (
            <div className="stack" style={{ gap: 6 }}>
              {history.map((h) => (
                <div key={h.id} className={cx('list-item', live.runId === h.id && 'selected')} style={{ padding: '8px 10px' }} onClick={() => openRun(h.id)}>
                  <div className="grow">
                    <div className="small truncate" style={{ fontWeight: 700 }}>{h.question}</div>
                    <div className="small dim">
                      {h.kind} · {h.status === 'done' ? '完成' : h.status === 'cancelled' ? '已停止' : h.status === 'failed' ? '失败' : '运行中'} · {fmtAgo(h.created_at)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="advisor-thread">
          <div className="advisor-messages" ref={chatRef} onScroll={onChatScroll}>
            {!live.runId ? (
              <div style={{ paddingTop: 30 }}>
                <Empty title="从一个具体问题开始" desc="定位会读取你的档案和本机通知；问答可以问流程，也可以让它读你的材料。" />
                <div className="row wrap" style={{ justifyContent: 'center', gap: 8 }}>
                  {['根据我的档案做一次院校定位', '夏令营和预推免有什么区别？', '我的个人陈述里提到了什么研究计划？'].map((q) => (
                    <button key={q} className="btn" onClick={() => start(q.includes('定位') ? '定位' : '问答', q)} disabled={!ai.configured || starting}>
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="chat">
                <div className="bubble user">{live.question}</div>
                {live.phase && running && !live.answer && (
                  <div className="small muted row" style={{ gap: 8 }}>
                    <Loader2 size={14} className="spin" /> {live.phase}
                  </div>
                )}
                {/* 步骤跟着本轮回答展示，历史记录复用同一组事件。 */}
                {live.tools.length > 0 && (
                  <details key={live.runId} className="card activity" open={running}>
                    <summary>工具活动 · 完成 {live.tools.filter(t => t.status === 'done').length} / {live.tools.length}
                      {live.tools.some(t => t.status === 'error') && ' · 有步骤失败'}
                      {live.tools.some(t => t.status === 'cancelled') && ' · 已停止'}
                    </summary>
                    {live.tools.map(t => (
                      <div className="activity-step" key={t.tool_call_id}>
                        <span>{({running:'进行中', done:'完成', error:'失败', cancelled:'已停止'})[t.status]}</span>
                        <div className="grow"><b>{t.title.replace(/^正在/, '')}</b>
                          <div className="small muted">{t.progress || t.error || t.summary}</div>
                          {t.sources?.map((src,i) => <button key={i} className="btn-link" onClick={() => openExternal(src.url)}>{src.title || '查看来源'} ↗</button>)}
                        </div>
                        {t.elapsed_ms != null && <small>{fmtDuration(t.elapsed_ms)}</small>}
                      </div>
                    ))}
                  </details>
                )}
                {(live.answer || running) && <div className={cx('bubble ai', running && 'streaming')}>{live.answer ? renderAnswer(live.answer) : running ? <span className="dim">正在思考…</span> : null}</div>}
                {live.error && (
                  <Callout tone="err" icon={<XCircle size={16} />}>
                    {live.error}
                  </Callout>
                )}
                {live.status === 'cancelled' && <Callout tone="warn">任务已停止。已完成的工具结果保留在上方。</Callout>}
                {live.recs.map((r) => (
                  <RecCard key={r.id || `${r.school}-${r.college}`} rec={r} onCreate={() => createApp(r)} />
                ))}
                {live.status === 'done' && !live.recs.length && live.kind === '定位' && (
                  <Callout tone="info">本次没有生成结构化建议。可以查看回答正文，或检查本机通知库里是否有与你的专业、地区匹配的公告。</Callout>
                )}
              </div>
            )}
          </div>
          <div className="advisor-dock">
            {!chatPinned && live.runId && (
              <button className="btn sm soft back-latest" onClick={() => { setChatPinned(true); if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight }}>
                <ArrowDown size={13} /> 回到最新
              </button>
            )}
            <div className="composer">
              <textarea
                rows={1}
                aria-label="输入问题"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="输入问题，Shift + Enter 换行…"
                onKeyDown={(e) => {
                  // 输入法回车选词时，保留正在编辑的问题。
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault()
                    start('问答')
                  }
                }}
              />
              <div className="composer-actions">
                <button className="btn ghost" onClick={() => start('定位')} disabled={running || starting || !ai.configured}>
                  <Compass size={15} /> 开始定位
                </button>
                <button className="btn primary" onClick={() => start('问答')} disabled={!input.trim() || running || starting || !ai.configured}>
                  <MessageSquare size={14} /> 发送
                </button>
              </div>
            </div>
            <div className="small dim advisor-note">招生条件以学校官网为准。</div>
          </div>
        </div>
      </div>
      <button style={{ display: 'none' }} onClick={close} aria-hidden />
    </div>
  )
}

// ---------------------------------------------------------------- 工具活动面板

function ToolPanel({ live, connected, onStop, onRetry, onReconnect, onToggle }: { live: Live; connected: boolean; onStop: () => void; onRetry: () => void; onReconnect: () => void; onToggle: (id: string) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const [atBottom, setAtBottom] = useState(true)
  const [unread, setUnread] = useState(0)
  const running = live.status === 'running'

  const scroller = () => ref.current?.parentElement as HTMLElement | null
  useEffect(() => {
    const el = scroller()
    if (!el) return
    if (atBottom) {
      el.scrollTop = el.scrollHeight
      setUnread(0)
    } else {
      setUnread((n) => n + 1)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live.tools.length, live.tools.map((t) => `${t.status}${t.progress || ''}`).join('|')])
  const onScroll = () => {
    const el = scroller()
    if (!el) return
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 40
    setAtBottom(near)
    if (near) setUnread(0)
  }
  useEffect(() => {
    const el = scroller()
    if (!el) return
    el.addEventListener('scroll', onScroll)
    return () => el.removeEventListener('scroll', onScroll)
  }, [])
  const toLatest = () => {
    const el = scroller()
    if (el) el.scrollTop = el.scrollHeight
    setAtBottom(true)
    setUnread(0)
  }

  return (
    <div ref={ref}>
      <div className="row" style={{ marginBottom: 10 }}>
        <span className={cx('dot', running ? (connected ? 'run' : 'warn') : connected ? 'ok' : '')} />
        <span className="small grow">
          {running ? (connected ? '运行中' : '已断开，任务仍在后台运行') : live.status === 'done' ? '已完成' : live.status === 'cancelled' ? '已停止' : '失败'}
          {live.lastSeq ? ` · 已接收 ${live.lastSeq} 条事件` : ''}
        </span>
        {!connected && running && (
          <button className="btn sm soft" onClick={onReconnect}>
            重新连接
          </button>
        )}
        {running ? (
          <button className="btn sm danger" onClick={onStop}>
            <Square size={12} /> 停止
          </button>
        ) : (
          <button className="btn sm" onClick={onRetry}>
            <RotateCcw size={12} /> 重试
          </button>
        )}
      </div>
      {live.tools.length === 0 ? (
        <div className="small dim">工具开始执行时会立即出现在这里。</div>
      ) : (
        <div className="tool-list">
          {live.tools.map((t, i) => (
            <div key={t.tool_call_id} className={cx('tool-card', t.status === 'running' && 'running', t.status === 'error' && 'failed')}>
              <div className="tool-head" onClick={() => onToggle(t.tool_call_id)}>
                {t.expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span className={cx('dot', t.status === 'running' ? 'run' : t.status === 'done' ? 'ok' : t.status === 'error' ? 'err' : 'warn')} />
                <span className="grow">{t.title}</span>
                <span className="dim small nowrap">{t.elapsed_ms !== undefined ? fmtDuration(t.elapsed_ms) : ''}</span>
                <span className="dim small">#{i + 1}</span>
              </div>
              {t.expanded && (
                <>
                  {t.status === 'running' && t.progress && <div className="tool-progress">{t.progress}</div>}
                  {t.status !== 'running' && (
                    <div className="tool-body">
                      <div>{t.status === 'error' || t.status === 'cancelled' ? t.error : t.summary}</div>
                      {t.sources && t.sources.length > 0 && (
                        <div style={{ marginTop: 6 }}>
                          <div className="dim" style={{ marginBottom: 2 }}>来源</div>
                          {t.sources.map((s, j) => (
                            <div className="source" key={j}>
                              <span className="t">
                                <button className="btn-link" onClick={() => openExternal(s.url)} title={s.url}>
                                  {s.title || s.url} <ExternalLink size={10} />
                                </button>
                              </span>
                              <span className={cx('tag', s.verified_live ? 'ok' : '')}>{s.verified_live ? '已在线核对' : '本地缓存'}</span>
                              {s.year && <span className="tag outline">{s.year} 年</span>}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          ))}
        </div>
      )}
      {!atBottom && unread > 0 && (
        <button className="btn sm soft back-latest" onClick={toLatest} style={{ marginTop: 10 }}>
          <ArrowDown size={13} /> 回到最新（{unread} 条新记录）
        </button>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- 建议卡片

function RecCard({ rec, onCreate }: { rec: Recommendation; onCreate: () => void }) {
  const tone = rec.status === '符合硬性条件' ? 'ok' : rec.status === '不满足硬性条件' ? 'err' : 'warn'
  return (
    <div className="rec">
      <div className="rec-head">
        <div className="rec-title">
          {rec.school} {rec.college} {rec.program}
        </div>
        {rec.batch && <Tag>{rec.batch}</Tag>}
        <Tag tone={tone}>{rec.status}</Tag>
      </div>
      {rec.hard_conditions.length > 0 && (
        <>
          <div className="section-title" style={{ margin: '6px 0 2px' }}>官网明文条件</div>
          {rec.hard_conditions.map((c, i) => (
            <div className="cond" key={i}>
              <span className={cx('mark', c.met === true ? 'yes' : c.met === false ? 'no' : 'unk')}>{c.met === true ? '✓' : c.met === false ? '✗' : '?'}</span>
              <div className="grow">
                {c.requirement}
                <span className="dim"> · 你的情况：{c.your_value ?? '未填写'}</span>
                <div className="small dim pre-wrap">原文：{c.text}</div>
              </div>
              {c.source_url && (
                <button className="btn-link small nowrap" onClick={() => openExternal(c.source_url)}>
                  原文 <ExternalLink size={10} />
                </button>
              )}
            </div>
          ))}
        </>
      )}
      {rec.missing_evidence.length > 0 && (
        <>
          <div className="section-title" style={{ margin: '10px 0 2px' }}>缺少的证据 / 待核实</div>
          {rec.missing_evidence.map((m, i) => (
            <div className="cond" key={i}>
              <span className="mark unk">?</span>
              <div>{m}</div>
            </div>
          ))}
        </>
      )}
      {rec.match_reasons.length > 0 && (
        <>
          <div className="section-title" style={{ margin: '10px 0 2px' }}>匹配理由（AI 判断）</div>
          {rec.match_reasons.map((m, i) => (
            <div className="cond" key={i}>
              <span className="mark" style={{ color: 'var(--accent)' }}>◆</span>
              <div>{m.text}</div>
            </div>
          ))}
        </>
      )}
      {rec.sources.length > 0 && (
        <>
          <div className="section-title" style={{ margin: '10px 0 2px' }}>官方来源</div>
          {rec.sources.map((s, i) => (
            <div className="source small" key={i}>
              <span className="t">
                <button className="btn-link" onClick={() => openExternal(s.url)} title={s.url}>
                  {s.title} <ExternalLink size={10} />
                </button>
              </span>
              <span className={cx('tag', s.verified_live ? 'ok' : 'warn')}>{s.verified_live ? '已在线核对' : '本地缓存'}</span>
              <span className="tag outline">资料年份：{s.year || '官网未注明'}</span>
              {s.fetched_at && <span className="dim nowrap">{fmtDateTime(s.fetched_at)}</span>}
            </div>
          ))}
        </>
      )}
      {rec.next_actions.length > 0 && (
        <>
          <div className="section-title" style={{ margin: '10px 0 2px' }}>下一步行动</div>
          {rec.next_actions.map((a, i) => (
            <div className="cond" key={i}>
              <span className="mark" style={{ color: 'var(--text-3)' }}>→</span>
              <div>{a}</div>
            </div>
          ))}
        </>
      )}
      <div className="row" style={{ marginTop: 12 }}>
        <span className="grow small dim">
          {rec.status === '待核实' ? (
            <>
              <HelpCircle size={12} style={{ verticalAlign: -2 }} /> 证据不足或尚未核对原文，请以官网为准
            </>
          ) : (
            <>
              <CheckCircle2 size={12} style={{ verticalAlign: -2 }} /> 可作为参考
            </>
          )}
        </span>
        {rec.application_id ? (
          <span className="tag ok">已建立申请</span>
        ) : (
          <button className="btn sm primary" onClick={onCreate}>
            <Play size={12} /> 建立申请
          </button>
        )}
      </div>
    </div>
  )
}

export function _unused() {
  return [CircleHelp, Loading, fileUrl]
}

import React, { useLayoutEffect, useRef, useState } from 'react'
import { useToast } from './ui'

// 名称、默认宽度、最窄、最宽。预览原文时给网页多留一些空间。
const panes = {
  navigation: ['主导航', 232, 176, 380],
  detail: ['详情面板', 400, 320, 1050],
  notice: ['通知原文', 640, 330, 1240],
  conversations: ['会话列表', 252, 188, 440],
  schools: ['院校目录', 300, 195, 510],
  layout: ['排版设置', 360, 270, 540],
  manual: ['手册目录', 220, 158, 390],
  calendar: ['日程侧栏', 300, 216, 470],
  planner: ['首页月历', 286, 242, 440],
} as const

type Pane = keyof typeof panes
export function ResizeHandle({ pane }: { pane: Pane }) {
  const ref = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; width: number } | null>(null)
  const [name, initial, min, cap] = panes[pane]
  const [width, setWidth] = useState<number>(initial)
  const [max, setMax] = useState<number>(cap)
  const { push } = useToast()
  const right = ['detail', 'notice', 'calendar', 'planner'].includes(pane)
  const direction = right ? -1 : 1
  const clamp = (value: number) => Math.round(Math.max(min, Math.min(max, value)))

  useLayoutEffect(() => {
    const parent = ref.current!.parentElement!
    const panel = pane === 'notice' || pane === 'detail'
    const grid = !panel && pane !== 'navigation'
    const nav = document.querySelector<HTMLElement>('.sidebar')
    let active = true
    let changed = false
    const touched = () => { changed = true }
    const handle = ref.current!
    handle.addEventListener('pointerdown', touched)
    handle.addEventListener('keydown', touched)
    window.byq?.paneWidth?.(pane).then(saved => {
      if (active && !changed && saved != null) setWidth(saved)
    }).catch(() => push('侧栏宽度读取失败', 'err'))

    // 缩小窗口只限制显示宽度，放大后恢复用户选定的值。
    const measure = () => {
      const space = grid ? parent.clientWidth - (pane === 'conversations' ? 344 : 410)
        : panel ? window.innerWidth - (window.innerWidth <= 900 ? 8 : (nav?.offsetWidth || 0) + 360)
          : window.innerWidth - 710
      setMax(Math.max(min, Math.min(cap, space)))
    }
    const observer = new ResizeObserver(measure)
    if (grid) observer.observe(parent)
    if (panel && nav) observer.observe(nav)
    window.addEventListener('resize', measure)
    measure()
    return () => {
      active = false
      handle.removeEventListener('pointerdown', touched)
      handle.removeEventListener('keydown', touched)
      window.removeEventListener('resize', measure)
      observer.disconnect()
      if (drag.current) document.body.classList.remove('resizing')
    }
  }, [pane, cap, min, push])

  const displayed = clamp(width)
  useLayoutEffect(() => {
    const parent = ref.current!.parentElement!
    parent.style.setProperty('--pane-size', displayed + 'px')
    return () => { parent.style.removeProperty('--pane-size') }
  }, [displayed])

  const save = (value: number) => {
    setWidth(value)
    window.byq?.paneWidth?.(pane, value).catch(() => push('侧栏宽度保存失败', 'err'))
  }
  const finish = () => {
    if (!drag.current) return
    document.body.classList.remove('resizing')
    drag.current = null
    save(displayed)
  }
  return <div ref={ref} className="resize-handle" role="separator" tabIndex={0}
    aria-label={name + '宽度'} aria-orientation="vertical" aria-valuemin={min}
    aria-valuemax={max} aria-valuenow={displayed} aria-valuetext={displayed + ' 像素'}
    title={'拖动调整' + name + '宽度，双击恢复默认'}
    onDoubleClick={() => save(initial)}
    onPointerDown={event => {
      if (event.button !== 0 || !event.isPrimary) return
      event.currentTarget.setPointerCapture(event.pointerId)
      drag.current = { x: event.clientX, width: displayed }
      document.body.classList.add('resizing')
    }}
    onPointerMove={event => {
      const start = drag.current
      if (start && event.isPrimary) setWidth(clamp(start.width + (event.clientX - start.x) * direction))
    }}
    onLostPointerCapture={finish}
    onKeyDown={event => {
      if (event.key === 'Home') save(initial)
      else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        const step = event.shiftKey ? 32 : 8
        save(clamp(displayed + (event.key === 'ArrowRight' ? step : -step) * direction))
      } else return
      event.preventDefault()
    }} />
}

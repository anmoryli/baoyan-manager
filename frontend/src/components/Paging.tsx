import React, { useState } from 'react'

// 筛选后从第一页开始，删除末页最后一项时回到仍有内容的页。
export function usePages<T>(rows: T[], filter = '') {
  const [cursor, setCursor] = useState({ page: 1, size: 20, filter })
  const { size } = cursor
  const pages = Math.max(1, Math.ceil(rows.length / size))
  const page = cursor.filter === filter ? Math.min(cursor.page, pages) : 1
  if (page !== cursor.page || filter !== cursor.filter) setCursor({ page, size, filter })
  const go = (value: number) => setCursor({ page: Math.min(pages, Math.max(1, Math.trunc(value) || 1)), size, filter })
  const controls = rows.length > 20 && (
    <nav className="row wrap" aria-label="分页" style={{ marginBlock: 12, gap: 6 }}>
      <button className="btn sm" disabled={page === 1} onClick={() => go(page - 1)}>上一页</button>
      <input key={page} className="input sm" aria-label="跳至页码" style={{ width: 64 }} type="number" min={1} max={pages} defaultValue={page}
        onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}
        onBlur={e => { go(Number(e.target.value)); e.target.value = String(page) }} />
      <span className="small muted">共 {pages} 页</span>
      <button className="btn sm" disabled={page === pages} onClick={() => go(page + 1)}>下一页</button>
      <select aria-label="每页条数" className="select sm" value={size} onChange={e => setCursor({ page: 1, filter, size: Number(e.target.value) })}>
        {[20, 50, 100].map(n => <option key={n} value={n}>每页 {n} 条</option>)}
      </select>
    </nav>
  )
  return { controls, rows: rows.slice((page - 1) * size, page * size) }
}

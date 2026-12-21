import { ResizeHandle } from './ResizeHandle'
import React from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { Bell, BookOpen, Calendar, FileText, FolderOpen, Home, Info, Layers, MessageSquare, ShieldCheck } from 'lucide-react'
import { useApp } from '../state'
import { RightPanel } from './PdfViewer'
import { cx } from '../lib/format'

import { GraduationCap, Trophy, NotebookPen, BriefcaseBusiness } from 'lucide-react'

const NAV = [
  { to: '/', label: '首页', icon: Home, end: true },
  { to: '/growth', label: '成长计划', icon: NotebookPen },
  { to: '/study', label: '学业与推免', icon: GraduationCap },
  { to: '/catalog', label: '竞赛清单', icon: Trophy },
  { to: '/projects', label: '项目与经历', icon: BriefcaseBusiness },
  { to: '/notices', label: '保研通知', icon: Bell },
  { to: '/materials', label: '材料库', icon: FolderOpen },
  { to: '/applications', label: '多校申请', icon: Layers },
  { to: '/schedule', label: '保研日程', icon: Calendar },
  { to: '/ai', label: 'AI 助手', icon: MessageSquare },
]
const NAV2 = [
  { to: '/manual', label: '使用手册', icon: BookOpen },
  { to: '/privacy', label: '数据与隐私', icon: ShieldCheck },
  { to: '/about', label: '关于与帮助', icon: Info },
]

export function Layout({ children }: { children: React.ReactNode }) {
  const { reminders, profileMap, home } = useApp()
  const loc = useLocation()
  const missed = reminders?.missed_count || 0
  const pill = (() => {
    if (!reminders) return { tone: 'dim', text: '提醒服务：检查中' }
    if (reminders.state !== 'running') return { tone: 'warn', text: '提醒服务：已暂停' }
    if (!reminders.mail_configured) return { tone: 'warn', text: '提醒服务：运行中（未配置邮箱）' }
    return { tone: 'ok', text: '提醒服务：运行中' }
  })()
  const activeApps = home?.stats?.active_applications || 0
  return (
    <div className="app">
      <nav className="sidebar" aria-label="主导航">
        <ResizeHandle pane="navigation" />
        <div className="brand">
          <div className="brand-mark">保</div>
          <div>
            <div className="brand-name">保研全流程管理</div>
            <div className="brand-sub">{profileMap.name ? `${profileMap.name} · ${profileMap.undergrad_school || ''}` : '从建立档案开始'}</div>
          </div>
        </div>
        <div className="nav">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => cx('nav-item', isActive && 'active')}>
              <n.icon size={17} />
              {n.label}
              {n.to === '/applications' && activeApps > 0 && <span className="badge">{activeApps}</span>}
              {n.to === '/schedule' && missed > 0 && <span className="badge">{missed}</span>}
            </NavLink>
          ))}
          <div className="nav-section">帮助</div>
          {NAV2.map((n) => (
            <NavLink key={n.to} to={n.to} className={({ isActive }) => cx('nav-item', isActive && 'active')}>
              <n.icon size={17} />
              {n.label}
            </NavLink>
          ))}
        </div>
        <div className="sidebar-foot">
          <NavLink to="/schedule?tab=mail" className="nav-item" style={{ fontSize: 12.5 }} title="点击查看邮件提醒设置">
            <span className={cx('dot', pill.tone === 'dim' ? '' : pill.tone)} />
            <span className="truncate">{pill.text}</span>
          </NavLink>
          {missed > 0 && (
            <NavLink to="/schedule?tab=mail" className="small" style={{ padding: '0 12px', color: 'var(--warn)' }}>
              有 {missed} 条错过的提醒
            </NavLink>
          )}
          <div className="small dim" style={{ padding: '0 12px', display: 'flex', alignItems: 'center', gap: 6 }}>
            <FileText size={12} /> 数据保存在本机
          </div>
        </div>
      </nav>
      <main className="main" key={loc.pathname}>
        {children}
      </main>
      <RightPanel />
    </div>
  )
}

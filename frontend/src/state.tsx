import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from './lib/api'
import type { GlossaryItem, NextCard, ProfileField, ReminderStatus } from './lib/types'

type AppState = {
  ready: boolean
  profile: ProfileField[]
  profileMap: Record<string, string>
  profileStarted: boolean
  onboardingDone: boolean
  glossary: GlossaryItem[]
  reminders: ReminderStatus | null
  home: { cards: NextCard[]; stats: Record<string, number> } | null
  ai: { source?: 'local' | 'server'; configured: boolean; reason: string; model: string; base_url: string; api_key_set: boolean; api_key_hint: string }
  refreshProfile: () => Promise<void>
  refreshReminders: () => Promise<void>
  refreshHome: () => Promise<void>
  refreshAi: () => Promise<void>
  refreshAll: () => Promise<void>
}

const Ctx = createContext<AppState>(null as any)

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false)
  const [profile, setProfile] = useState<ProfileField[]>([])
  const [profileStarted, setProfileStarted] = useState(false)
  const [onboardingDone, setOnboardingDone] = useState(true)
  const [glossary, setGlossary] = useState<GlossaryItem[]>([])
  const [reminders, setReminders] = useState<ReminderStatus | null>(null)
  const [home, setHome] = useState<AppState['home']>(null)
  const [ai, setAi] = useState<AppState['ai']>({ configured: false, reason: '', model: '', base_url: '', api_key_set: false, api_key_hint: '' })

  const refreshProfile = useCallback(async () => {
    const r = await api('/api/profile')
    setProfile(r.fields)
    setProfileStarted(r.started)
    setOnboardingDone(r.onboarding_done)
  }, [])
  const refreshReminders = useCallback(async () => {
    try {
      setReminders(await api('/api/reminders/status'))
    } catch {
      /* ignore */
    }
  }, [])
  const refreshHome = useCallback(async () => {
    try {
      const r = await api('/api/home')
      setHome({ cards: r.cards, stats: r.stats })
    } catch {
      /* ignore */
    }
  }, [])
  const refreshAi = useCallback(async () => {
    try {
      setAi(await api('/api/ai/config'))
    } catch {
      /* ignore */
    }
  }, [])
  const refreshAll = useCallback(async () => {
    await Promise.all([refreshProfile(), refreshReminders(), refreshHome(), refreshAi()])
  }, [refreshProfile, refreshReminders, refreshHome, refreshAi])

  useEffect(() => {
    ;(async () => {
      try {
        const g = await api('/api/glossary')
        setGlossary(g.items || [])
      } catch {
        /* ignore */
      }
      await refreshAll()
      setReady(true)
    })()
  }, [refreshAll])

  // 提醒服务状态轮询（界面要清楚显示它是否在运行）
  useEffect(() => {
    const t = setInterval(refreshReminders, 20000)
    return () => clearInterval(t)
  }, [refreshReminders])

  const profileMap: Record<string, string> = {}
  for (const f of profile) profileMap[f.key] = f.value

  return (
    <Ctx.Provider value={{ ready, profile, profileMap, profileStarted, onboardingDone, glossary, reminders, home, ai, refreshProfile, refreshReminders, refreshHome, refreshAi, refreshAll }}>
      {children}
    </Ctx.Provider>
  )
}

export function useApp() {
  return useContext(Ctx)
}

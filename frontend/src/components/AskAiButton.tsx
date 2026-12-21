import React from 'react'
import { MessageSquare } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

export type AiContext = {
  page: 'home' | 'profile' | 'notices' | 'materials' | 'applications' | 'schedule'
  application_id?: number
  material_id?: number
  notice_id?: number
  event_id?: number
}

export type AiLaunch = {
  question: string
  context: AiContext
  autoStart?: boolean
}

export function AskAiButton({ question, context, label = '问 AI' }: {
  question: string
  context: AiContext
  label?: string
}) {
  const nav = useNavigate()
  const launch: AiLaunch = { question, context, autoStart: true }
  return (
    <button className="btn" onClick={() => nav('/ai', { state: launch })}>
      <MessageSquare size={14} /> {label}
    </button>
  )
}

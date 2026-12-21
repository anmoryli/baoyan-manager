import React from 'react'
import { HashRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AppStateProvider, useApp } from './state'
import { GlossaryProvider } from './components/Term'
import { PanelProvider } from './components/PdfViewer'
import { ErrorBoundary, Loading, ToastProvider } from './components/ui'
import { Layout } from './components/Layout'
import Onboarding from './pages/Onboarding'
import Home from './pages/Home'
import Growth from './pages/Growth'
import Study from './pages/Study'
import Projects from './pages/Projects'
import Catalog from './pages/Catalog'
import Profile from './pages/Profile'
import Notices from './pages/Notices'
import Materials from './pages/Materials'
import Applications from './pages/Applications'
import Schedule from './pages/Schedule'
import { AdvisorArchive } from './pages/AiAdvisor'
import Assistants from './pages/Assistants'
import Manual from './pages/Manual'
import Privacy from './pages/Privacy'
import { DeviceGate } from './components/DeviceGate'
import About from './pages/About'

function Shell() {
  const { ready, onboardingDone, glossary } = useApp()
  const loc = useLocation()
  if (!ready) {
    return (
      <div className="app">
        <div className="main">
          <Loading large text="正在启动保研全流程管理…" />
        </div>
      </div>
    )
  }
  const free = loc.pathname === '/manual' || loc.pathname === '/about'
  return (
    <GlossaryProvider items={glossary}>
      <Layout>
        {!onboardingDone && !free ? (
          <Onboarding />
        ) : (
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/growth" element={<Growth />} />
            <Route path="/study" element={<Study />} />
            <Route path="/projects" element={<Projects />} />
            <Route path="/catalog" element={<Catalog />} />
            <Route path="/profile" element={<Profile />} />
            <Route path="/notices" element={<Notices />} />
            <Route path="/materials" element={<Materials />} />
            <Route path="/applications" element={<Applications />} />
            <Route path="/applications/:id" element={<Applications />} />
            <Route path="/schedule" element={<Schedule />} />
            <Route path="/ai" element={<Assistants />} />
            <Route path="/ai/records" element={<AdvisorArchive />} />
            <Route path="/manual" element={<Manual />} />
            <Route path="/privacy" element={<Privacy />} />
            <Route path="/about" element={<About />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
      </Layout>
    </GlossaryProvider>
  )
}

export default function App() {
  return (
    <ErrorBoundary>
      <ToastProvider>
        <DeviceGate>
          <AppStateProvider>
            <PanelProvider>
              <HashRouter>
                <Shell />
              </HashRouter>
            </PanelProvider>
          </AppStateProvider>
        </DeviceGate>
      </ToastProvider>
    </ErrorBoundary>
  )
}

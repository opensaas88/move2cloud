/**
 * App — Composant racine de l'application Cloud Migration Tool.
 *
 * Organise le workflow en 3 étapes :
 *   1. Configuration (credentials S3 + OVH)
 *   2. Upload (envoi de l'image .vmdk / .qcow2 ou de l'archive .ova / vzdump vers S3)
 *   3. Conversion & Import (VMDK / QCOW2 → QCOW2 contrôlé → Glance)
 *
 * Look & feel : tableau de bord clair et épuré (cartes blanches,
 * ombres douces, badges d'icônes arrondis, accent vert émeraude).
 */

import { useState, useEffect } from 'react'
import {
  Settings as SettingsIcon, Upload, Workflow,
  Cloud, Check, ArrowRight, LogOut, Loader2
} from 'lucide-react'
import SettingsPanel from './components/Settings'
import UploadPanel from './components/Upload'
import TaskMonitor from './components/TaskMonitor'
import Login from './components/Login'
import SovereigntyBanner from './components/SovereigntyBanner'
import { getAuthConfig, getCurrentUser, logout } from './api/client'

// Définition des étapes du workflow
const TABS = [
  { id: 'settings',   label: 'Configuration', hint: 'Credentials S3 & OpenStack', icon: SettingsIcon },
  { id: 'upload',     label: 'Upload disque', hint: 'Envoi vers Object Storage',  icon: Upload },
  { id: 'conversion', label: 'Conversion',    hint: 'QCOW2 → Glance',             icon: Workflow },
]

export default function App() {
  const [activeTab, setActiveTab] = useState('settings')
  const [configured, setConfigured] = useState(false)
  const [uploadedFile, setUploadedFile] = useState(null)

  // ── Authentification (GitHub OAuth, optionnelle) ──
  const [authChecked, setAuthChecked] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)
  const [user, setUser] = useState(null)

  useEffect(() => {
    (async () => {
      try {
        const cfg = await getAuthConfig()
        if (cfg.data.github_enabled) {
          setAuthRequired(true)
          try {
            const me = await getCurrentUser()
            setUser(me.data)
          } catch {
            setUser(null) // 401 → non connecté
          }
        }
      } catch {
        // Backend indisponible : on n'impose pas l'auth (dev)
      } finally {
        setAuthChecked(true)
      }
    })()
  }, [])

  const handleLogout = async () => {
    try { await logout() } catch { /* ignore */ }
    setUser(null)
  }

  // Passage automatique à l'étape suivante
  const handleConfigured = (ok) => {
    setConfigured(ok)
    if (ok) setActiveTab('upload')
  }

  const handleFileUploaded = (fileInfo) => {
    setUploadedFile(fileInfo)
    setTimeout(() => setActiveTab('conversion'), 800)
  }

  const activeIdx = TABS.findIndex(t => t.id === activeTab)
  const isComplete = (id) =>
    (id === 'settings' && configured) || (id === 'upload' && !!uploadedFile)
  const isEnabled = (id) =>
    id === 'settings' || ((id === 'upload' || id === 'conversion') && configured)

  // ── Garde d'authentification ──
  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-6 h-6 text-brand-500 animate-spin" />
      </div>
    )
  }
  if (authRequired && !user) {
    return <Login />
  }

  return (
    <div className="min-h-screen">
      {/* ── Barre supérieure ─────────────────────── */}
      <header className="sticky top-0 z-20 bg-white/80 backdrop-blur-md border-b border-gray-100">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="icon-badge w-10 h-10 bg-brand-50 border border-brand-100">
              <Cloud className="w-5 h-5 text-brand-500" />
            </div>
            <div className="leading-tight">
              <h1 className="text-[15px] font-bold text-gray-900 tracking-tight">
                Cloud Migration
              </h1>
              <p className="text-xs text-gray-400">VMDK / QCOW2 → OVHcloud</p>
            </div>
          </div>

          {/* Pastilles de statut + utilisateur connecté */}
          <div className="flex items-center gap-2">
            <div className="hidden sm:flex items-center gap-2">
              <StatusPill ok={configured} label="Config" />
              <StatusPill ok={!!uploadedFile} label="Upload" />
            </div>
            {user && (
              <div className="flex items-center gap-2 pl-2 sm:border-l sm:border-gray-100">
                {user.avatar_url && (
                  <img
                    src={user.avatar_url}
                    alt={user.login}
                    className="w-7 h-7 rounded-full border border-gray-200"
                  />
                )}
                <span className="hidden sm:block text-xs font-medium text-gray-600">
                  {user.login}
                </span>
                <button
                  onClick={handleLogout}
                  title="Se déconnecter"
                  className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-400 hover:text-gray-600 transition-colors"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* ── Contenu principal ────────────────────── */}
      <main className="max-w-3xl mx-auto px-4 sm:px-6 py-8 sm:py-12">

        {/* ── En-tête de page ────────────────────── */}
        <div className="text-center mb-10 animate-slide-up">
          <div className="icon-badge w-16 h-16 bg-brand-50 border border-brand-100 mx-auto mb-5">
            <Cloud className="w-8 h-8 text-brand-500" strokeWidth={1.75} />
          </div>
          <h2 className="text-3xl font-bold text-gray-900 tracking-tight">
            Cloud Migration Tool
          </h2>
          <p className="text-[15px] text-gray-400 mt-2 max-w-md mx-auto">
            Migrez vos images VMware{' '}
            <span className="font-mono text-gray-500">.vmdk</span>,{' '}
            <span className="font-mono text-gray-500">.ova</span>, Proxmox{' '}
            <span className="font-mono text-gray-500">.qcow2</span> /{' '}
            <span className="font-mono text-gray-500">vzdump</span> vers OVHcloud
            Public Cloud — Object Storage, contrôles de compatibilité, conversion QCOW2 et import Glance.
          </p>
        </div>

        {/* ── Bandeau souveraineté ───────────────── */}
        <div className="mb-6">
          <SovereigntyBanner />
        </div>

        {/* ── Stepper horizontal ─────────────────── */}
        <nav className="flex items-center mb-8">
          {TABS.map((tab, idx) => {
            const done = isComplete(tab.id)
            const active = activeTab === tab.id
            const enabled = isEnabled(tab.id)
            return (
              <div key={tab.id} className="flex items-center flex-1 last:flex-none">
                <button
                  onClick={() => enabled && setActiveTab(tab.id)}
                  disabled={!enabled}
                  className={`group flex items-center gap-3 ${enabled ? 'cursor-pointer' : 'cursor-not-allowed'}`}
                >
                  <span
                    className={`icon-badge w-10 h-10 text-sm font-semibold border transition-all duration-200
                      ${done
                        ? 'bg-brand-500 border-brand-500 text-white'
                        : active
                          ? 'bg-white border-brand-400 text-brand-600 shadow-card ring-4 ring-brand-50'
                          : enabled
                            ? 'bg-white border-gray-200 text-gray-400 group-hover:border-gray-300'
                            : 'bg-gray-50 border-gray-200 text-gray-300'}`}
                  >
                    {done ? <Check className="w-5 h-5" /> : idx + 1}
                  </span>
                  <span className="hidden sm:block text-left">
                    <span className={`block text-sm font-semibold leading-tight
                      ${active || done ? 'text-gray-900' : 'text-gray-400'}`}>
                      {tab.label}
                    </span>
                    <span className="block text-xs text-gray-400">{tab.hint}</span>
                  </span>
                </button>
                {idx < TABS.length - 1 && (
                  <div className="flex-1 h-px mx-3 sm:mx-4 bg-gray-200 relative overflow-hidden">
                    <div
                      className={`absolute inset-0 bg-brand-500 transition-transform duration-500 origin-left
                        ${activeIdx > idx || isComplete(tab.id) ? 'scale-x-100' : 'scale-x-0'}`}
                    />
                  </div>
                )}
              </div>
            )
          })}
        </nav>

        {/* ── Panneau actif ──────────────────────── */}
        <div key={activeTab}>
          {activeTab === 'settings' && (
            <SettingsPanel onConfigured={handleConfigured} />
          )}
          {activeTab === 'upload' && (
            <UploadPanel onFileUploaded={handleFileUploaded} />
          )}
          {activeTab === 'conversion' && (
            <TaskMonitor uploadedFile={uploadedFile} />
          )}
        </div>

        {/* ── Pied de page ───────────────────────── */}
        <footer className="mt-14 flex items-center justify-center gap-2 text-xs text-gray-400">
          <span>FastAPI + React</span>
          <span className="text-gray-300">·</span>
          <span className="flex items-center gap-1">
            Object Storage <ArrowRight className="w-3 h-3" /> QCOW2 <ArrowRight className="w-3 h-3" /> Glance
          </span>
        </footer>
      </main>
    </div>
  )
}

/** Petite pastille de statut affichée dans la barre supérieure. */
function StatusPill({ ok, label }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border
        ${ok
          ? 'bg-brand-50 border-brand-100 text-brand-600'
          : 'bg-gray-50 border-gray-200 text-gray-400'}`}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${ok ? 'bg-brand-500' : 'bg-gray-300'}`} />
      {label}
    </span>
  )
}

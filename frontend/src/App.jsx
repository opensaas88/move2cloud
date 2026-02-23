/**
 * App — Composant racine de l'application Cloud Migration Tool.
 *
 * Organise le workflow en 3 étapes :
 *   1. Configuration (credentials S3 + OVH)
 *   2. Upload (envoi du VMDK vers S3)
 *   3. Conversion & Import (VMDK → QCOW2 → Glance)
 */

import { useState } from 'react'
import {
  Settings as SettingsIcon, Upload, Workflow,
  ChevronRight, Cloud, Server
} from 'lucide-react'
import SettingsPanel from './components/Settings'
import UploadPanel from './components/Upload'
import TaskMonitor from './components/TaskMonitor'

// Définition des étapes du workflow
const TABS = [
  { id: 'settings',   label: 'Configuration', icon: SettingsIcon },
  { id: 'upload',     label: 'Upload VMDK',   icon: Upload },
  { id: 'conversion', label: 'Conversion',    icon: Workflow },
]

export default function App() {
  const [activeTab, setActiveTab] = useState('settings')
  const [configured, setConfigured] = useState(false)
  const [uploadedFile, setUploadedFile] = useState(null)

  // Passage automatique à l'étape suivante
  const handleConfigured = (ok) => {
    setConfigured(ok)
    if (ok) setActiveTab('upload')
  }

  const handleFileUploaded = (fileInfo) => {
    setUploadedFile(fileInfo)
    // Passer automatiquement à l'étape conversion après un court délai
    setTimeout(() => setActiveTab('conversion'), 800)
  }

  return (
    <div className="min-h-screen bg-surface-950 relative overflow-hidden">
      {/* ── Fond décoratif ─────────────────────── */}
      <div className="fixed inset-0 pointer-events-none">
        {/* Gradient mesh subtil */}
        <div className="absolute top-0 left-1/4 w-[600px] h-[600px]
          bg-accent-600/[0.03] rounded-full blur-[120px]" />
        <div className="absolute bottom-0 right-1/4 w-[500px] h-[500px]
          bg-ovh/[0.03] rounded-full blur-[100px]" />
        {/* Grille de points */}
        <div className="absolute inset-0 opacity-[0.015]"
          style={{
            backgroundImage: 'radial-gradient(circle, white 1px, transparent 1px)',
            backgroundSize: '32px 32px'
          }}
        />
      </div>

      {/* ── Layout principal ───────────────────── */}
      <div className="relative z-10 max-w-2xl mx-auto px-4 py-8 md:py-12">

        {/* ── Header ───────────────────────────── */}
        <header className="text-center mb-8 space-y-3">
          {/* Logo animé */}
          <div className="flex items-center justify-center gap-3 mb-4">
            <div className="w-10 h-10 rounded-xl bg-sky-500/10 border border-sky-500/20
              flex items-center justify-center">
              <Cloud className="w-5 h-5 text-sky-400" />
            </div>
            <div className="flex items-center gap-1 text-gray-600">
              <ChevronRight className="w-4 h-4" />
              <ChevronRight className="w-4 h-4 -ml-2" />
            </div>
            <div className="w-10 h-10 rounded-xl bg-ovh/10 border border-ovh-light/20
              flex items-center justify-center">
              <Server className="w-5 h-5 text-ovh-light" />
            </div>
          </div>

          <h1 className="text-2xl font-bold text-white tracking-tight">
            Cloud Migration Tool
          </h1>
          <p className="text-sm text-gray-500 max-w-md mx-auto">
            Migrez vos images VMware <span className="font-mono text-gray-400">.vmdk</span> vers
            OVHcloud Public Cloud — via Object Storage (S3), conversion QCOW2,
            et import automatique dans Glance.
          </p>
        </header>

        {/* ── Navigation par onglets ────────────── */}
        <nav className="flex items-center gap-1 p-1 bg-surface-900/50 border border-white/[0.04]
          rounded-xl mb-6">
          {TABS.map((tab, idx) => {
            const Icon = tab.icon
            const isActive = activeTab === tab.id
            const isEnabled = tab.id === 'settings' ||
              (tab.id === 'upload' && configured) ||
              (tab.id === 'conversion' && configured)

            return (
              <button
                key={tab.id}
                onClick={() => isEnabled && setActiveTab(tab.id)}
                disabled={!isEnabled}
                className={`flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg
                  text-xs font-medium transition-all duration-200
                  ${isActive
                    ? 'bg-white/[0.06] text-white shadow-sm'
                    : isEnabled
                      ? 'text-gray-500 hover:text-gray-300 hover:bg-white/[0.02]'
                      : 'text-gray-700 cursor-not-allowed'
                  }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">{tab.label}</span>
                {/* Badge de complétion */}
                {tab.id === 'settings' && configured && (
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                )}
                {tab.id === 'upload' && uploadedFile && (
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                )}
              </button>
            )
          })}
        </nav>

        {/* ── Indicateur de progression workflow ── */}
        <div className="flex items-center gap-2 mb-6 px-1">
          {TABS.map((tab, idx) => (
            <div key={tab.id} className="flex items-center gap-2 flex-1">
              <div className={`h-0.5 flex-1 rounded-full transition-all duration-500
                ${(tab.id === 'settings' && configured) ||
                  (tab.id === 'upload' && uploadedFile)
                  ? 'bg-emerald-500/50'
                  : activeTab === tab.id
                    ? 'bg-accent-500/50'
                    : 'bg-white/[0.04]'
                }`}
              />
            </div>
          ))}
        </div>

        {/* ── Contenu de l'onglet actif ────────── */}
        <main>
          {activeTab === 'settings' && (
            <SettingsPanel onConfigured={handleConfigured} />
          )}
          {activeTab === 'upload' && (
            <UploadPanel onFileUploaded={handleFileUploaded} />
          )}
          {activeTab === 'conversion' && (
            <TaskMonitor uploadedFile={uploadedFile} />
          )}
        </main>

        {/* ── Footer ──────────────────────────── */}
        <footer className="mt-12 text-center text-[11px] text-gray-700">
          Cloud Migration Tool — POC · FastAPI + React · OVH Object Storage → QCOW2 → Glance
        </footer>
      </div>
    </div>
  )
}

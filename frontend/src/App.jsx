/**
 * App — Composant racine de l'application Cloud Migration Tool.
 *
 * Organise le workflow en 3 étapes :
 *   1. Configuration (credentials S3 + OVH)
 *   2. Upload (envoi de l'image .vmdk / .qcow2 ou de l'archive .ova / vzdump vers S3)
 *   3. Conversion & Import (VMDK / QCOW2 → QCOW2 contrôlé → Glance)
 *
 * Look & feel : DA de la page /offre/ de PBSaaS — en-tête blanc collant,
 * bandeau d'accueil en dégradé vert pâle, étapes en cartes, bandeau
 * souveraineté en section marine, accent vert #047857.
 */

import { useState, useEffect } from 'react'
import {
  Settings as SettingsIcon, Upload, Workflow,
  BookOpen, Cloud, Check, ArrowRight, LogOut, Loader2
} from 'lucide-react'
import SettingsPanel from './components/Settings'
import UploadPanel from './components/Upload'
import TaskMonitor from './components/TaskMonitor'
import Login from './components/Login'
import SovereigntyBanner from './components/SovereigntyBanner'
import StyleToggles from './style/StyleToggles'
import FranceMap from './style/FranceMap'
import { ServerStack } from './style/ServerArt'
import { useStyle } from './style/style'
import { getAuthConfig, getCurrentUser, getSystemStorage, logout } from './api/client'
import { getConfiguredRegion } from './utils/sovereignty'
import { formatGo } from './utils/storage'

// Définition des étapes du workflow
const TABS = [
  { id: 'settings',   label: 'Configuration', hint: 'Credentials S3 & OpenStack', icon: SettingsIcon },
  { id: 'upload',     label: 'Upload', more: ' disque', hint: 'Envoi vers Object Storage',  icon: Upload },
  { id: 'conversion', label: 'Conversion',    hint: 'QCOW2 → Glance',             icon: Workflow },
]

export default function App() {
  const lumiere = useStyle() === 'lumiere'
  const [activeTab, setActiveTab] = useState('settings')
  const [configured, setConfigured] = useState(false)
  const [uploadedFile, setUploadedFile] = useState(null)
  const [region, setRegion] = useState(getConfiguredRegion)

  // ── Authentification (GitHub OAuth et/ou comptes locaux) ──
  const [authChecked, setAuthChecked] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)
  const [authMethods, setAuthMethods] = useState({ github: false, local: false })
  const [user, setUser] = useState(null)

  useEffect(() => {
    (async () => {
      try {
        const cfg = await getAuthConfig()
        const methods = { github: !!cfg.data.github_enabled, local: !!cfg.data.local_enabled }
        setAuthMethods(methods)
        // Session obligatoire dès qu'une méthode de connexion est configurée.
        if (methods.github || methods.local) {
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

  // ── Pastille « Disque : N Go libres » (en-tête) ──
  // Rafraîchie toutes les 60 s, à chaque changement d'étape et au retour sur
  // l'onglet du navigateur. Masquée si la volumétrie est indisponible.
  const appVisible = authChecked && (!authRequired || !!user)
  const [disk, setDisk] = useState(null)
  useEffect(() => {
    if (!appVisible) return undefined
    let alive = true
    const load = () => {
      getSystemStorage()
        .then(res => { if (alive) setDisk(res.data) })
        .catch(() => { if (alive) setDisk(null) })
    }
    load()
    const timer = setInterval(load, 60_000)
    const onVisible = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [appVisible, activeTab])

  const handleLogout = async () => {
    try { await logout() } catch { /* ignore */ }
    setUser(null)
  }

  /**
   * État de la configuration remonté par l'écran « Configuration ».
   * On ne passe à l'étape suivante qu'après une validation par l'opérateur
   * (`advance`) : une simple relecture de l'état (ouverture de l'écran,
   * changement de profil) doit laisser la configuration modifiable.
   */
  const handleConfigured = (ok, { advance = false } = {}) => {
    setConfigured(ok)
    if (ok && advance) setActiveTab('upload')
  }

  const handleFileUploaded = (fileInfo) => {
    setUploadedFile(fileInfo)
    setTimeout(() => setActiveTab('conversion'), 800)
  }

  const isComplete = (id) =>
    (id === 'settings' && configured) || (id === 'upload' && !!uploadedFile)
  const isEnabled = (id) =>
    id === 'settings' || ((id === 'upload' || id === 'conversion') && configured)

  // Une seule navigation dans le DOM : dans l'en-tête en Lumière, au-dessus du
  // panneau en classique.
  const renderSteps = () => (
    <nav aria-label="Étapes" className="step-nav grid grid-cols-1 sm:grid-cols-3 gap-3 mb-5">
      {TABS.map((tab, idx) => {
        const done = isComplete(tab.id)
        const active = activeTab === tab.id
        const enabled = isEnabled(tab.id)
        return (
          <button
            key={tab.id}
            onClick={() => enabled && setActiveTab(tab.id)}
            disabled={!enabled}
            aria-current={active ? 'step' : undefined}
            className={`step flex items-center gap-3 text-left bg-white border rounded-da px-4 py-3.5 transition-shadow
              ${active ? 'border-brand-fill shadow-halo' : 'border-line'}
              ${enabled ? 'cursor-pointer hover:border-brand-200' : 'cursor-not-allowed opacity-60'}`}
          >
            <span
              data-done={done || undefined}
              className={`step-num w-8 h-8 rounded-xl grid place-items-center text-[13px] font-black flex-none
                ${active
                  ? 'bg-brand-500 text-white'
                  : done
                    ? 'bg-brand-50 text-brand-500'
                    : 'bg-slate-100 text-muted'}`}
            >
              {done && !active ? <Check className="w-4 h-4" strokeWidth={3} aria-label="terminée" /> : idx + 1}
            </span>
            <span className="min-w-0">
              <span className="step-label block text-sm font-bold text-gray-900 leading-tight">
                {tab.label}{tab.more && <span className="step-more">{tab.more}</span>}
              </span>
              <span className="step-hint block text-xs text-muted">{tab.hint}</span>
            </span>
          </button>
        )
      })}
    </nav>
  )

  // ── Garde d'authentification ──
  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-6 h-6 text-brand-fill animate-spin" />
      </div>
    )
  }
  if (authRequired && !user) {
    return (
      <Login
        githubEnabled={authMethods.github}
        localEnabled={authMethods.local}
        onLoggedIn={setUser}
      />
    )
  }

  return (
    <div className="app-shell min-h-screen bg-white" data-step={activeTab}>
      {/* ── En-tête blanc collant (navigation de /offre/) ── */}
      <header className="app-header sticky top-0 z-20 bg-white/90 backdrop-blur-md border-b border-line">
        <div className="app-bar max-w-[1100px] mx-auto px-4 sm:px-6 h-16 flex items-center gap-3.5">
          <div className="app-brand flex items-center gap-2.5 min-w-0">
            <span className="only-classique icon-badge w-[34px] h-[34px] bg-brand-500 text-white flex-none" aria-hidden="true">
              <Cloud className="w-[18px] h-[18px]" />
            </span>
            <div className="leading-tight min-w-0">
              <h1 className="text-base font-black tracking-tight text-gray-900">
                Cloud Migration
              </h1>
              <p className="only-classique text-[11px] font-semibold text-muted truncate">VMware → OpenStack · OVHcloud</p>
            </div>
          </div>

          {lumiere && renderSteps()}

          <span className="only-classique flex-1" />

          {/* `contents` : le groupe ne compte pas dans la mise en page classique. */}
          <div className="app-tools contents">
            {/* Pastilles de statut + utilisateur connecté */}
            <div className="only-classique hidden sm:flex items-center gap-2">
              <StatusPill ok={configured} label="Configuration" />
              <StatusPill ok={!!uploadedFile} label="Upload" />
            </div>
            {disk && <DiskPill disk={disk} />}
            {/* Nouvel onglet : un envoi de fichier en cours n'est pas interrompu. */}
            <a href="/?guide" target="_blank" rel="noopener" title="Guide utilisateur (nouvel onglet)"
              aria-label="Guide utilisateur (nouvel onglet)"
              className="app-tool inline-flex items-center gap-1.5 p-1.5 rounded-lg text-[13px] font-semibold text-brand-500
                hover:bg-brand-50 transition-colors flex-none">
              <BookOpen className="w-4 h-4" aria-hidden="true" />
              <span className="only-classique hidden sm:inline">Guide</span>
            </a>
            <StyleToggles />
            {user && (
              <div className="app-account flex items-center gap-2 sm:pl-3 sm:border-l sm:border-line">
                {user.avatar_url ? (
                  <img
                    src={user.avatar_url}
                    alt={user.login}
                    className="app-avatar w-7 h-7 rounded-full border border-line"
                  />
                ) : (
                  <span aria-hidden="true"
                    className="app-avatar w-7 h-7 rounded-full grid place-items-center text-[12px] font-extrabold text-white
                      bg-gradient-to-br from-brand-400 to-brand-500">
                    {(user.login || '?').slice(0, 2).toUpperCase()}
                  </span>
                )}
                <span className="app-login hidden sm:block text-[13px] font-semibold text-muted">
                  {user.login}
                </span>
                <button
                  onClick={handleLogout}
                  title="Se déconnecter"
                  aria-label="Se déconnecter"
                  className="app-tool p-1.5 rounded-lg hover:bg-gray-100 text-muted hover:text-gray-900 transition-colors"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* ── Bandeau d'accueil (hero de /offre/) ── */}
      <section className="home-hero border-b border-line pt-10 pb-9 sm:pt-11 sm:pb-10">
        <div className="max-w-[1100px] mx-auto px-4 sm:px-6">
          <div className="home-badge inline-flex items-center gap-2 mb-4 rounded-[20px] px-3.5 py-1 text-[11.5px] font-extrabold
            uppercase tracking-[0.08em] text-brand-600 border">
            <span className="only-classique w-[7px] h-[7px] rounded-full bg-brand-fill" aria-hidden="true" />
            Souverain · OVHcloud France · VMware → OpenStack
          </div>
          <h2 className="home-title font-black tracking-[-0.03em] leading-[1.12] text-gray-900">
            Migrez vos VM vers OVHcloud,{' '}<br />
            <span className="text-brand-500">sans perdre le fil</span>
          </h2>
          <p className="home-lead text-[15px] text-muted max-w-[560px] mt-2.5">
            Disques <code>.vmdk</code>, <code>.ova</code>, <code>.qcow2</code> et sauvegardes{' '}
            <code>vzdump</code> : envoi vers l'Object Storage, contrôles de compatibilité,
            conversion QCOW2 et import Glance.
          </p>
          {/* La source, l'arrivée. La flèche remplace le trait de la carte sur téléphone. */}
          <div className="only-lumiere home-hardware" aria-hidden="true">
            <ServerStack count={3} />
            <svg className="home-arrow" viewBox="0 0 64 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" focusable="false">
              <path d="M2 12h58M51 3l9 9-9 9" />
            </svg>
            <FranceMap region={region} />
          </div>
        </div>
      </section>

      {/* ── Contenu principal ────────────────────── */}
      <main className="app-main max-w-[1100px] mx-auto px-4 sm:px-6 pt-7 pb-12">

        {/* ── Étapes en cartes ───────────────────── */}
        {!lumiere && renderSteps()}

        {/* ── Bandeau souveraineté (section marine) ── */}
        <div className="sov-slot mb-6">
          <SovereigntyBanner />
        </div>

        {/* ── Panneau actif ──────────────────────── */}
        <div key={activeTab} className="step-panel max-w-3xl mx-auto" data-step={activeTab}>
          {activeTab === 'settings' && (
            <SettingsPanel
              onConfigured={handleConfigured}
              onRegionChange={setRegion}
              // L'image envoyée est dans le bucket de l'ancien profil.
              onProfileChange={() => setUploadedFile(null)}
            />
          )}
          {activeTab === 'upload' && (
            <UploadPanel onFileUploaded={handleFileUploaded} />
          )}
          {activeTab === 'conversion' && (
            <TaskMonitor uploadedFile={uploadedFile} />
          )}
        </div>

        {/* ── Pied de page ───────────────────────── */}
        <footer className="app-footer mt-14 flex items-center justify-center gap-2 text-xs text-muted">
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

/**
 * Pastille de l'espace disponible sur le disque de conversion (TEMP_DIR).
 * Orange quand le serveur signale `low` (moins de 10 % ou de 50 Go).
 */
function DiskPill({ disk }) {
  const free = formatGo(disk.available_bytes)
  return (
    <span
      className={`disk-pill pill ${disk.low
        ? 'bg-amber-50 border-amber-300 text-amber-800'
        : 'tone-ok bg-brand-50 border-brand-200 text-brand-600'}`}
      title={`Disque de conversion : ${free} libres sur ${formatGo(disk.total_bytes)}`}
      data-testid="disk-pill"
      data-low={disk.low ? 'true' : 'false'}
    >
      <span className={`w-[7px] h-[7px] rounded-full ${disk.low ? 'bg-amber-500' : 'bg-brand-fill'}`} aria-hidden="true" />
      {/* Sous 640 px, seul le chiffre s'affiche ; le reste reste lu à voix haute.
          Un seul enfant texte : le `gap` de la pastille ne s'y glisse pas. */}
      <span>
        <span className="disk-label sr-only sm:not-sr-only">Disque :&nbsp;</span>
        {free}
        <span className="sr-only sm:not-sr-only">&nbsp;libres</span>
      </span>
    </span>
  )
}

/** Petite pastille de statut affichée dans la barre supérieure. */
function StatusPill({ ok, label }) {
  return (
    <span
      className={`pill ${ok
        ? 'bg-brand-50 border-brand-200 text-brand-600'
        : 'bg-white border-line text-muted'}`}
    >
      <span className={`w-[7px] h-[7px] rounded-full ${ok ? 'bg-brand-fill' : 'bg-gray-300'}`} aria-hidden="true" />
      {label}
    </span>
  )
}

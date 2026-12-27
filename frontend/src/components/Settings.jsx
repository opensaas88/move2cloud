/**
 * Settings — Formulaire de saisie des credentials S3 (OVH Object Storage)
 * et OpenStack (OVHcloud). Permet de tester chaque connexion indépendamment.
 */

import { useState, useEffect } from 'react'
import {
  CloudCog, CheckCircle2, XCircle, Loader2,
  ChevronDown, ShieldCheck, LogOut
} from 'lucide-react'
import {
  saveS3Credentials, saveOVHCredentials,
  testS3Connection, testOVHConnection, getConfigStatus, disconnectCredentials
} from '../api/client'
import ProfileSelector from './ProfileSelector'
import Notifications from './Notifications'

// Mapping région → endpoint OVH (constante de module : pas recréée à chaque rendu)
const OVH_S3_REGIONS = {
  gra: { label: 'Gravelines (GRA)', endpoint: 'https://s3.gra.io.cloud.ovh.net' },
  sbg: { label: 'Strasbourg (SBG)', endpoint: 'https://s3.sbg.io.cloud.ovh.net' },
  rbx: { label: 'Roubaix (RBX)',    endpoint: 'https://s3.rbx.io.cloud.ovh.net' },
}

// Persistance locale de la configuration NON SENSIBLE uniquement.
// On ne stocke JAMAIS les secrets (access_key, secret_key, password).
const STORAGE_KEY = 'cmt.config.v1'
const S3_PERSIST_FIELDS = ['region', 'bucket_name', 'endpoint_url']
const OVH_PERSIST_FIELDS = ['auth_url', 'project_id', 'username', 'region', 'user_domain_name']

const pick = (obj, fields) =>
  fields.reduce((acc, k) => (obj[k] !== undefined ? { ...acc, [k]: obj[k] } : acc), {})

function loadPersisted() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}
  } catch {
    return {}
  }
}

// ── Champ de formulaire réutilisable ────────
function Field({ label, name, value, onChange, type = 'text', placeholder, mono = false }) {
  return (
    <div className="space-y-1.5">
      <label className="field-label">{label}</label>
      <input
        type={type}
        name={name}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        className={`input-field ${mono ? 'font-mono text-xs' : ''}`}
      />
    </div>
  )
}

// ── Icône de statut ───────────────────────
function StatusBadge({ status }) {
  if (status === 'loading') return <Loader2 className="cfg-status w-4 h-4 text-brand-500 animate-spin" />
  if (status === 'ok')      return <CheckCircle2 className="cfg-status tone-ok w-4 h-4 text-brand-500" />
  if (status === 'error')   return <XCircle className="cfg-status w-4 h-4 text-red-500" />
  return <div className="cfg-status w-4 h-4 rounded-full border-2 border-gray-200" />
}

/**
 * @param {object} props
 * @param {(ok: boolean, options?: {advance?: boolean}) => void} [props.onConfigured]
 *   État de la configuration ; `advance` seulement après une validation réussie.
 * @param {() => void} [props.onProfileChange] Appelé quand le profil actif change.
 */
export default function Settings({ onConfigured, onProfileChange }) {
  // ── État des formulaires (pré-rempli depuis localStorage, hors secrets) ──
  const persisted = loadPersisted()
  const [s3, setS3] = useState({
    access_key: '', secret_key: '', region: 'gra', bucket_name: '',
    endpoint_url: 'https://s3.gra.io.cloud.ovh.net',
    ...(persisted.s3 || {}),
  })
  const [ovh, setOvh] = useState({
    auth_url: 'https://auth.cloud.ovh.net/v3',
    project_id: '', username: '', password: '',
    region: 'GRA11', user_domain_name: 'Default',
    ...(persisted.ovh || {}),
  })

  // Persister la configuration non sensible à chaque modification
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        s3: pick(s3, S3_PERSIST_FIELDS),
        ovh: pick(ovh, OVH_PERSIST_FIELDS),
      }))
    } catch { /* quota/private mode : ignorer */ }
  }, [s3, ovh])

  // ── État de l'UI ──────────────────────────
  const [s3Status, setS3Status] = useState(null) // null | 'loading' | 'ok' | 'error'
  const [ovhStatus, setOvhStatus] = useState(null)
  const [s3Error, setS3Error] = useState('')
  const [ovhError, setOvhError] = useState('')
  const [s3Open, setS3Open] = useState(true)
  const [ovhOpen, setOvhOpen] = useState(true)
  const [disconnecting, setDisconnecting] = useState(false)

  // Charger l'état de la configuration (au montage et à chaque changement de profil)
  const loadStatus = async () => {
    try {
      const { data } = await getConfigStatus()
      setS3Status(data.s3_configured ? 'ok' : null)
      setOvhStatus(data.ovh_configured ? 'ok' : null)
      onConfigured?.(!!(data.s3_configured && data.ovh_configured))
      return data
    } catch {
      return null // Pas de backend, ignorer
    }
  }

  useEffect(() => { loadStatus() }, [])

  // Le changement de profil recharge la configuration du nouveau client
  // et vide les champs propres à l'ancien : ses accès ne doivent pas pouvoir
  // être enregistrés par erreur dans le profil d'un autre client.
  const handleProfileChange = async () => {
    setS3Error(''); setOvhError('')
    setS3(prev => ({ ...prev, access_key: '', secret_key: '', bucket_name: '' }))
    setOvh(prev => ({ ...prev, project_id: '', username: '', password: '' }))
    onProfileChange?.()
    const data = await loadStatus()
    if (!data) return
    setS3(prev => ({
      ...prev,
      bucket_name: data.s3_bucket || '',
      region: data.s3_region || prev.region,
      endpoint_url: data.s3_endpoint || prev.endpoint_url,
    }))
    setOvh(prev => ({
      ...prev,
      project_id: data.ovh_project_id || '',
      region: data.ovh_region || prev.region,
    }))
  }

  // Synchroniser l'endpoint quand la région change
  const handleS3RegionChange = (e) => {
    const region = e.target.value
    const info = OVH_S3_REGIONS[region]
    setS3({ ...s3, region, endpoint_url: info?.endpoint || s3.endpoint_url })
  }

  // ── Handlers de changement ────────────────
  const handleS3Change = (e) => setS3({ ...s3, [e.target.name]: e.target.value })
  const handleOvhChange = (e) => setOvh({ ...ovh, [e.target.name]: e.target.value })

  // ── Sauvegarde & Test S3 ──────────────────
  const handleSaveS3 = async () => {
    setS3Status('loading'); setS3Error('')
    try {
      await saveS3Credentials(s3)
      await testS3Connection()
      setS3Status('ok')
      if (ovhStatus === 'ok') onConfigured?.(true, { advance: true })
    } catch (err) {
      setS3Status('error')
      setS3Error(err.response?.data?.detail || 'Connexion S3 échouée')
    }
  }

  // ── Sauvegarde & Test OVH ─────────────────
  const handleSaveOvh = async () => {
    setOvhStatus('loading'); setOvhError('')
    try {
      await saveOVHCredentials(ovh)
      await testOVHConnection()
      setOvhStatus('ok')
      if (s3Status === 'ok') onConfigured?.(true, { advance: true })
    } catch (err) {
      setOvhStatus('error')
      setOvhError(err.response?.data?.detail || 'Connexion OVH échouée')
    }
  }

  // ── Déconnexion : effacer les identifiants pour les resaisir ──
  const handleDisconnect = async () => {
    if (disconnecting) return
    if (!window.confirm(
      'Déconnexion : effacer les identifiants du profil actif ? '
      + 'Vous pourrez les resaisir ensuite.'
    )) return
    setDisconnecting(true)
    try {
      await disconnectCredentials()
    } catch { /* best-effort : on réinitialise l'UI de toute façon */ } finally {
      // Vider les champs sensibles et réactiver la saisie
      setS3((prev) => ({ ...prev, access_key: '', secret_key: '' }))
      setOvh((prev) => ({ ...prev, password: '' }))
      setS3Status(null); setOvhStatus(null)
      setS3Error(''); setOvhError('')
      setS3Open(true); setOvhOpen(true)
      onConfigured?.(false)
      setDisconnecting(false)
    }
  }

  return (
    <div className="step-config space-y-5 animate-slide-up">
      {/* ── Sélecteur de profil client (multi-tenant MSP) ── */}
      <ProfileSelector onProfileChange={handleProfileChange} />

      {/* ── Bandeau déconnexion (visible une fois des identifiants enregistrés) ── */}
      {(s3Status === 'ok' || ovhStatus === 'ok') && (
        <div className="cfg-session card px-5 py-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-sm text-gray-600">
            <CheckCircle2 className="tone-ok w-4 h-4 text-brand-500 flex-shrink-0" />
            <span>Identifiants enregistrés pour ce profil.</span>
          </div>
          <button
            onClick={handleDisconnect}
            disabled={disconnecting}
            title="Effacer les identifiants pour les resaisir"
            className="cfg-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold
              border border-gray-200 text-gray-600 hover:bg-gray-50 hover:border-gray-300
              disabled:opacity-40 transition-colors flex-shrink-0"
          >
            {disconnecting
              ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
              : <LogOut className="w-3.5 h-3.5" />}
            Déconnexion
          </button>
        </div>
      )}

      {/* ── Section Object Storage ────────────── */}
      <section className="cfg-card cfg-access card overflow-hidden">
        <button
          onClick={() => setS3Open(!s3Open)}
          className="cfg-head w-full flex items-center justify-between px-5 py-4 hover:bg-gray-50/60 transition-colors"
        >
          <div className="flex items-center gap-3.5">
            <div className="cfg-icon icon-badge w-10 h-10 bg-accent-50 border border-accent-100">
              <CloudCog className="w-5 h-5 text-accent-500" />
            </div>
            <div className="text-left">
              <h3 className="cfg-title text-[15px] font-black tracking-tight text-gray-900">OVH Object Storage</h3>
              <p className="cfg-sub text-xs text-gray-400">Stockage S3-compatible — SBG / RBX / GRA</p>
            </div>
          </div>
          <div className="flex items-center gap-2.5">
            <StatusBadge status={s3Status} />
            <ChevronDown className={`cfg-chevron w-4 h-4 text-gray-300 transition-transform ${s3Open ? '' : '-rotate-90'}`} />
          </div>
        </button>

        {s3Open && (
          <div className="cfg-body px-5 pb-5 space-y-3.5 border-t border-gray-100">
            <div className="cfg-fields pt-4 grid grid-cols-2 gap-3.5">
              <Field label="Access Key" name="access_key" value={s3.access_key}
                     onChange={handleS3Change} placeholder="0a1b2c3d4e5f…" mono />
              <Field label="Secret Key" name="secret_key" value={s3.secret_key}
                     onChange={handleS3Change} type="password" placeholder="••••••••" mono />
              <div className="space-y-1.5">
                <label className="field-label">Région</label>
                <select
                  name="region"
                  value={s3.region}
                  onChange={handleS3RegionChange}
                  className="input-field"
                >
                  {Object.entries(OVH_S3_REGIONS).map(([key, { label }]) => (
                    <option key={key} value={key}>{label}</option>
                  ))}
                </select>
              </div>
              <Field label="Nom du bucket" name="bucket_name" value={s3.bucket_name}
                     onChange={handleS3Change} placeholder="my-vmdk-bucket" />
              <div className="col-span-2">
                <Field label="Endpoint S3" name="endpoint_url" value={s3.endpoint_url}
                       onChange={handleS3Change} mono />
              </div>
            </div>

            {s3Error && (
              <p className="cfg-error text-xs text-red-500 bg-red-50 border border-red-100 px-3 py-2 rounded-lg">{s3Error}</p>
            )}

            <button
              onClick={handleSaveS3}
              disabled={s3Status === 'loading' || !s3.access_key || !s3.secret_key || !s3.bucket_name}
              className="btn btn-primary w-full"
            >
              {s3Status === 'loading' ? 'Connexion en cours…' : 'Sauvegarder & Tester'}
            </button>
          </div>
        )}
      </section>

      {/* ── Section OVH OpenStack ─────────────── */}
      <section className="cfg-card cfg-access card overflow-hidden">
        <button
          onClick={() => setOvhOpen(!ovhOpen)}
          className="cfg-head w-full flex items-center justify-between px-5 py-4 hover:bg-gray-50/60 transition-colors"
        >
          <div className="flex items-center gap-3.5">
            <div className="cfg-icon icon-badge w-10 h-10 bg-ovh-50 border border-indigo-100">
              <ShieldCheck className="w-5 h-5 text-ovh-light" />
            </div>
            <div className="text-left">
              <h3 className="cfg-title text-[15px] font-black tracking-tight text-gray-900">OVHcloud OpenStack</h3>
              <p className="cfg-sub text-xs text-gray-400">Glance — catalogue d'images</p>
            </div>
          </div>
          <div className="flex items-center gap-2.5">
            <StatusBadge status={ovhStatus} />
            <ChevronDown className={`cfg-chevron w-4 h-4 text-gray-300 transition-transform ${ovhOpen ? '' : '-rotate-90'}`} />
          </div>
        </button>

        {ovhOpen && (
          <div className="cfg-body px-5 pb-5 space-y-3.5 border-t border-gray-100">
            <div className="cfg-fields pt-4 grid grid-cols-2 gap-3.5">
              <div className="col-span-2">
                <Field label="URL d'authentification" name="auth_url" value={ovh.auth_url}
                       onChange={handleOvhChange} mono />
              </div>
              <Field label="Project ID" name="project_id" value={ovh.project_id}
                     onChange={handleOvhChange} placeholder="abc123def456…" mono />
              <Field label="Région" name="region" value={ovh.region}
                     onChange={handleOvhChange} placeholder="GRA11" />
              <Field label="Utilisateur OpenStack" name="username" value={ovh.username}
                     onChange={handleOvhChange} placeholder="user-xxxxxx" />
              <Field label="Mot de passe" name="password" value={ovh.password}
                     onChange={handleOvhChange} type="password" placeholder="••••••••" />
            </div>

            {ovhError && (
              <p className="cfg-error text-xs text-red-500 bg-red-50 border border-red-100 px-3 py-2 rounded-lg">{ovhError}</p>
            )}

            <button
              onClick={handleSaveOvh}
              disabled={ovhStatus === 'loading' || !ovh.project_id || !ovh.username || !ovh.password}
              className="btn btn-primary w-full"
            >
              {ovhStatus === 'loading' ? 'Connexion en cours…' : 'Sauvegarder & Tester'}
            </button>
          </div>
        )}
      </section>

      {/* ── Section Notifications de fin de migration ── */}
      <Notifications />
    </div>
  )
}

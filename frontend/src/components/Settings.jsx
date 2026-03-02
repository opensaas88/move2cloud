/**
 * Settings — Formulaire de saisie des credentials AWS S3 et OVHcloud.
 * Permet de tester chaque connexion indépendamment.
 */

import { useState, useEffect } from 'react'
import {
  KeyRound, CloudCog, CheckCircle2, XCircle, Loader2,
  ChevronDown, ChevronRight, ShieldCheck
} from 'lucide-react'
import {
  saveS3Credentials, saveOVHCredentials,
  testS3Connection, testOVHConnection, getConfigStatus
} from '../api/client'

// ── Champ de formulaire réutilisable ────────
function Field({ label, name, value, onChange, type = 'text', placeholder, mono = false }) {
  return (
    <div className="space-y-1.5">
      <label className="block text-xs font-medium text-gray-400 uppercase tracking-wider">
        {label}
      </label>
      <input
        type={type}
        name={name}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        className={`w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06] rounded-lg
          text-sm text-gray-200 placeholder-gray-600 transition-all duration-200
          hover:border-white/10 focus:border-accent-500/40
          ${mono ? 'font-mono text-xs' : ''}`}
      />
    </div>
  )
}

export default function Settings({ onConfigured }) {
  // ── État des formulaires ──────────────────
  const [s3, setS3] = useState({
    access_key: '', secret_key: '', region: 'gra', bucket_name: '',
    endpoint_url: 'https://s3.gra.io.cloud.ovh.net'
  })
  const [ovh, setOvh] = useState({
    auth_url: 'https://auth.cloud.ovh.net/v3',
    project_id: '', username: '', password: '',
    region: 'GRA11', user_domain_name: 'Default'
  })

  // ── État de l'UI ──────────────────────────
  const [s3Status, setS3Status] = useState(null) // null | 'loading' | 'ok' | 'error'
  const [ovhStatus, setOvhStatus] = useState(null)
  const [s3Error, setS3Error] = useState('')
  const [ovhError, setOvhError] = useState('')
  const [s3Open, setS3Open] = useState(true)
  const [ovhOpen, setOvhOpen] = useState(true)

  // Charger l'état de la configuration au montage
  useEffect(() => {
    getConfigStatus().then(res => {
      if (res.data.s3_configured) setS3Status('ok')
      if (res.data.ovh_configured) setOvhStatus('ok')
      if (res.data.s3_configured && res.data.ovh_configured) {
        onConfigured?.(true)
      }
    }).catch(() => { /* Pas de backend, ignorer */ })
  }, [])

  // Mapping région → endpoint OVH
  const OVH_S3_REGIONS = {
    gra: { label: 'Gravelines (GRA)', endpoint: 'https://s3.gra.io.cloud.ovh.net' },
    sbg: { label: 'Strasbourg (SBG)', endpoint: 'https://s3.sbg.io.cloud.ovh.net' },
    rbx: { label: 'Roubaix (RBX)', endpoint: 'https://s3.rbx.io.cloud.ovh.net' },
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
      // Vérifier si tout est configuré
      if (ovhStatus === 'ok') onConfigured?.(true)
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
      if (s3Status === 'ok') onConfigured?.(true)
    } catch (err) {
      setOvhStatus('error')
      setOvhError(err.response?.data?.detail || 'Connexion OVH échouée')
    }
  }

  // ── Icône de statut ───────────────────────
  const StatusBadge = ({ status }) => {
    if (status === 'loading') return <Loader2 className="w-4 h-4 text-accent-400 animate-spin" />
    if (status === 'ok') return <CheckCircle2 className="w-4 h-4 text-emerald-400" />
    if (status === 'error') return <XCircle className="w-4 h-4 text-red-400" />
    return <div className="w-4 h-4 rounded-full border border-white/10" />
  }

  return (
    <div className="space-y-4 animate-slide-up">
      {/* ── Section Object Storage ────────────── */}
      <div className="bg-surface-900/40 border border-white/[0.04] rounded-xl overflow-hidden">
        <button
          onClick={() => setS3Open(!s3Open)}
          className="w-full flex items-center justify-between px-5 py-4 hover:bg-white/[0.02] transition-colors"
        >
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-sky-500/10 flex items-center justify-center">
              <CloudCog className="w-4.5 h-4.5 text-sky-400" />
            </div>
            <div className="text-left">
              <h3 className="text-sm font-semibold text-gray-200">OVH Object Storage</h3>
              <p className="text-xs text-gray-500">Stockage S3-compatible (SBG / RBX / GRA)</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={s3Status} />
            {s3Open ? <ChevronDown className="w-4 h-4 text-gray-500" />
                     : <ChevronRight className="w-4 h-4 text-gray-500" />}
          </div>
        </button>

        {s3Open && (
          <div className="px-5 pb-5 space-y-3 border-t border-white/[0.03]">
            <div className="pt-4 grid grid-cols-2 gap-3">
              <Field label="Access Key" name="access_key" value={s3.access_key}
                     onChange={handleS3Change} placeholder="0a1b2c3d4e5f…" mono />
              <Field label="Secret Key" name="secret_key" value={s3.secret_key}
                     onChange={handleS3Change} type="password" placeholder="••••••••" mono />
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-gray-400 uppercase tracking-wider">
                  Région
                </label>
                <select
                  name="region"
                  value={s3.region}
                  onChange={handleS3RegionChange}
                  className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06] rounded-lg
                    text-sm text-gray-200 transition-all duration-200
                    hover:border-white/10 focus:border-accent-500/40"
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
              <p className="text-xs text-red-400 bg-red-400/5 px-3 py-2 rounded-lg">{s3Error}</p>
            )}

            <button
              onClick={handleSaveS3}
              disabled={s3Status === 'loading' || !s3.access_key || !s3.secret_key || !s3.bucket_name}
              className="w-full py-2.5 rounded-lg text-sm font-medium transition-all duration-200
                bg-sky-500/10 text-sky-400 hover:bg-sky-500/20 disabled:opacity-30 disabled:cursor-not-allowed"
            >
              {s3Status === 'loading' ? 'Connexion en cours…' : 'Sauvegarder & Tester'}
            </button>
          </div>
        )}
      </div>

      {/* ── Section OVH ──────────────────────── */}
      <div className="bg-surface-900/40 border border-white/[0.04] rounded-xl overflow-hidden">
        <button
          onClick={() => setOvhOpen(!ovhOpen)}
          className="w-full flex items-center justify-between px-5 py-4 hover:bg-white/[0.02] transition-colors"
        >
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-ovh/10 flex items-center justify-center">
              <ShieldCheck className="w-4.5 h-4.5 text-ovh-light" />
            </div>
            <div className="text-left">
              <h3 className="text-sm font-semibold text-gray-200">OVHcloud</h3>
              <p className="text-xs text-gray-500">OpenStack Glance — Catalogue d'images</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={ovhStatus} />
            {ovhOpen ? <ChevronDown className="w-4 h-4 text-gray-500" />
                      : <ChevronRight className="w-4 h-4 text-gray-500" />}
          </div>
        </button>

        {ovhOpen && (
          <div className="px-5 pb-5 space-y-3 border-t border-white/[0.03]">
            <div className="pt-4 grid grid-cols-2 gap-3">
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
              <p className="text-xs text-red-400 bg-red-400/5 px-3 py-2 rounded-lg">{ovhError}</p>
            )}

            <button
              onClick={handleSaveOvh}
              disabled={ovhStatus === 'loading' || !ovh.project_id || !ovh.username || !ovh.password}
              className="w-full py-2.5 rounded-lg text-sm font-medium transition-all duration-200
                bg-ovh/10 text-ovh-light hover:bg-ovh/20 disabled:opacity-30 disabled:cursor-not-allowed"
            >
              {ovhStatus === 'loading' ? 'Connexion en cours…' : 'Sauvegarder & Tester'}
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

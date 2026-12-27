/**
 * ProfileSelector — Sélecteur de profil client (multi-tenant MSP).
 *
 * Permet à un MSP de cloisonner les credentials par client : chaque profil
 * possède son propre jeu S3 + OpenStack. Basculer de profil recharge la
 * configuration correspondante.
 */

import { useState, useEffect } from 'react'
import { Users, Plus, Trash2, Check } from 'lucide-react'
import {
  listProfiles, createProfile, selectProfile, deleteProfile,
} from '../api/client'

const DEFAULT_PROFILE = 'default'

export default function ProfileSelector({ onProfileChange }) {
  const [profiles, setProfiles] = useState([])
  const [active, setActive] = useState(DEFAULT_PROFILE)
  const [creating, setCreating] = useState(false)
  const [newName, setNewName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = async () => {
    try {
      const res = await listProfiles()
      setProfiles(res.data)
      const current = res.data.find((p) => p.active)
      if (current) setActive(current.name)
    } catch {
      /* backend indisponible : ignorer */
    }
  }

  useEffect(() => { refresh() }, [])

  const handleSelect = async (name) => {
    if (name === active || busy) return
    setBusy(true); setError('')
    try {
      await selectProfile(name)
      setActive(name)
      await refresh()
      onProfileChange?.(name)
    } catch (err) {
      setError(err.response?.data?.detail || 'Changement de profil impossible')
    } finally {
      setBusy(false)
    }
  }

  const handleCreate = async () => {
    const name = newName.trim()
    if (!name) return
    setBusy(true); setError('')
    try {
      await createProfile(name)
      setNewName(''); setCreating(false)
      await refresh()
      onProfileChange?.(name)
    } catch (err) {
      setError(err.response?.data?.detail || 'Création impossible (nom invalide ?)')
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async (name, e) => {
    e.stopPropagation()
    if (name === DEFAULT_PROFILE || busy) return
    if (!window.confirm(`Supprimer le profil client « ${name} » et ses credentials ?`)) return
    setBusy(true); setError('')
    try {
      await deleteProfile(name)
      await refresh()
      onProfileChange?.(DEFAULT_PROFILE)
    } catch (err) {
      setError(err.response?.data?.detail || 'Suppression impossible')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="cfg-card profiles card px-5 py-4 space-y-3">
      <div className="flex items-center gap-3">
        <div className="cfg-icon icon-badge w-10 h-10 bg-brand-50 border border-brand-100">
          <Users className="w-5 h-5 text-brand-500" />
        </div>
        <div className="flex-1">
          <h3 className="cfg-title text-[15px] font-black tracking-tight text-gray-900">Profil client</h3>
          <p className="cfg-sub text-xs text-gray-400">
            Cloisonne les credentials par client (MSP / multi-tenant)
          </p>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {profiles.map((p) => (
          <button
            key={p.name}
            onClick={() => handleSelect(p.name)}
            disabled={busy}
            aria-pressed={p.active}
            className={`profile-chip group inline-flex items-center gap-1.5 pl-2.5 pr-2 py-1.5 rounded-xl text-xs font-medium border transition-all
              ${p.active
                ? 'bg-brand-50 border-brand-200 text-brand-700'
                : 'bg-white border-gray-200 text-gray-500 hover:border-gray-300'}`}
            title={p.s3_bucket ? `Bucket : ${p.s3_bucket}` : 'Profil non configuré'}
          >
            {p.active && <Check className="w-3.5 h-3.5" />}
            <span>{p.name}</span>
            <span className={`profile-dot w-1.5 h-1.5 rounded-full ${p.s3_configured && p.ovh_configured ? 'is-ready bg-brand-500' : 'bg-gray-300'}`} />
            {p.name !== DEFAULT_PROFILE && (
              <Trash2
                onClick={(e) => handleDelete(p.name, e)}
                className="profile-delete w-3.5 h-3.5 text-gray-300 hover:text-red-500 transition-colors"
              />
            )}
          </button>
        ))}

        {creating ? (
          <div className="inline-flex items-center gap-1">
            <input
              autoFocus
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') handleCreate(); if (e.key === 'Escape') setCreating(false) }}
              placeholder="nom du client"
              className="profile-name input-field !py-1.5 !px-2.5 text-xs w-36"
            />
            <button
              onClick={handleCreate}
              disabled={busy || !newName.trim()}
              className="cfg-btn cfg-btn-main px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-brand-50 text-brand-600 hover:bg-brand-100 disabled:opacity-40"
            >
              OK
            </button>
          </div>
        ) : (
          <button
            onClick={() => setCreating(true)}
            disabled={busy}
            className="cfg-btn inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-medium border border-dashed border-gray-300 text-gray-400 hover:text-gray-600 hover:border-gray-400 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" /> Nouveau client
          </button>
        )}
      </div>

      {error && (
        <p className="cfg-error text-xs text-red-500 bg-red-50 border border-red-100 px-3 py-2 rounded-lg">{error}</p>
      )}
    </section>
  )
}

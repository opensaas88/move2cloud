/**
 * BucketBrowser — Explorateur des buckets Object Storage du profil actif.
 *
 * Permet de naviguer dans les buckets (dossiers ou recherche récursive),
 * d'y repérer les images VMware (.vmdk) et Proxmox / KVM (.qcow2), de les
 * pré-vérifier (en-tête lu à distance, sans téléchargement) et de les
 * sélectionner — y compris dans plusieurs buckets — pour migration vers
 * OVHcloud Public Cloud. La sélection est remontée au parent via `onChange`.
 *
 * Props :
 *   - selected : Array<{bucket, key, name, platform, format, size}>
 *   - onChange : (selection) => void
 */

import { useEffect, useMemo, useState } from 'react'
import {
  Database, Folder, ChevronRight, RefreshCw, Loader2, Search, ShieldCheck,
  ShieldAlert, HardDrive, Home, AlertTriangle, X,
} from 'lucide-react'
import { listBuckets, browseBucket, preflightImage } from '../api/client'
import { apiErrorMessage } from '../utils/errors'
import { formatSize } from '../utils/format'
import { FORMAT_LABELS, PLATFORMS, breadcrumbs, folderLabel, isArchiveFormat, selectionId } from '../utils/disk'

const PLATFORM_FILTERS = [
  { id: 'all', label: 'Toutes' },
  { id: 'vmware', label: 'VMware' },
  { id: 'proxmox', label: 'Proxmox' },
  { id: 'kvm', label: 'KVM' },
]

/** Résumé lisible d'une pré-vérification réussie (format, archive, taille virtuelle). */
function describePreflight(report) {
  const archive = report.archive
  const parts = [
    archive
      ? `${FORMAT_LABELS[archive.format]}${archive.vm_name ? ` « ${archive.vm_name} »` : ''} → disque ${archive.boot_disk || '?'}`
      : report.vmdk_create_type || FORMAT_LABELS[report.source_format] || report.source_format,
    archive?.guest_os && `OS ${archive.guest_os}`,
    archive?.firmware && archive.firmware.toUpperCase(),
    report.virtual_size_bytes && `disque virtuel ${formatSize(report.virtual_size_bytes)}`,
    archive?.other_disks?.length && `${archive.other_disks.length} autre(s) disque(s) non migré(s)`,
  ]
  return parts.filter(Boolean).join(', ')
}

export default function BucketBrowser({ selected, onChange }) {
  const [buckets, setBuckets] = useState([])
  const [bucket, setBucket] = useState('')
  const [prefix, setPrefix] = useState('')
  const [recursive, setRecursive] = useState(false)
  const [platform, setPlatform] = useState('all')
  const [listing, setListing] = useState({ folders: [], images: [], nextToken: null })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [checks, setChecks] = useState({}) // selectionId → {loading, compatible, report, error}

  // Charger les buckets au montage
  useEffect(() => {
    listBuckets()
      .then(res => {
        const list = res.data.buckets || []
        setBuckets(list)
        const configured = list.find(b => b.configured) || list[0]
        if (configured) setBucket(configured.name)
      })
      .catch(err => setError(apiErrorMessage(err)))
  }, [])

  // Recharger la liste à chaque changement de bucket / dossier / mode
  useEffect(() => {
    if (bucket) load({ reset: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bucket, prefix, recursive])

  const load = async ({ reset }) => {
    setLoading(true)
    setError('')
    try {
      const res = await browseBucket({
        bucket, prefix, recursive,
        continuationToken: reset ? undefined : listing.nextToken,
      })
      const { folders, images, next_token: nextToken } = res.data
      const withBucket = images.map(img => ({ ...img, bucket }))
      setListing(prev => reset
        ? { folders, images: withBucket, nextToken }
        : { folders: [...prev.folders, ...folders], images: [...prev.images, ...withBucket], nextToken })
    } catch (err) {
      setError(apiErrorMessage(err))
      if (reset) setListing({ folders: [], images: [], nextToken: null })
    } finally {
      setLoading(false)
    }
  }

  const selectedIds = useMemo(() => new Set(selected.map(selectionId)), [selected])

  const visibleImages = listing.images.filter(img => platform === 'all' || img.platform === platform)
  const selectableVisible = visibleImages.filter(img => img.migratable)
  const allVisibleSelected = selectableVisible.length > 0
    && selectableVisible.every(img => selectedIds.has(selectionId(img)))

  const toggle = (img) => {
    const id = selectionId(img)
    onChange(selectedIds.has(id)
      ? selected.filter(s => selectionId(s) !== id)
      : [...selected, img])
  }

  const toggleAllVisible = () => {
    if (allVisibleSelected) {
      const visibleIds = new Set(selectableVisible.map(selectionId))
      onChange(selected.filter(s => !visibleIds.has(selectionId(s))))
    } else {
      const toAdd = selectableVisible.filter(img => !selectedIds.has(selectionId(img)))
      onChange([...selected, ...toAdd])
    }
  }

  const runPreflight = async (img) => {
    const id = selectionId(img)
    setChecks(prev => ({ ...prev, [id]: { loading: true } }))
    try {
      const res = await preflightImage(img.key, img.bucket)
      setChecks(prev => ({ ...prev, [id]: { loading: false, ...res.data } }))
    } catch (err) {
      setChecks(prev => ({ ...prev, [id]: { loading: false, error: apiErrorMessage(err) } }))
    }
  }

  // Pré-vérification séquentielle de la sélection (limite la charge S3)
  const preflightSelection = async () => {
    for (const img of selected) {
      // eslint-disable-next-line no-await-in-loop
      await runPreflight(img)
    }
  }

  const openFolder = (folderPrefix) => { setRecursive(false); setPrefix(folderPrefix) }

  return (
    <div className="buckets space-y-3">
      {/* ── Bucket + mode de recherche ── */}
      <div className="buckets-bar flex flex-wrap items-end gap-2">
        <div className="flex-1 min-w-[12rem] space-y-1.5">
          <label className="field-label">Bucket Object Storage</label>
          <select value={bucket} onChange={(e) => { setBucket(e.target.value); setPrefix('') }}
            className="input-field font-mono">
            {buckets.map(b => (
              <option key={b.name} value={b.name}>{b.name}{b.configured ? ' (configuré)' : ''}</option>
            ))}
          </select>
        </div>
        <button onClick={() => setRecursive(r => !r)} aria-pressed={recursive}
          className={`buckets-tool flex items-center gap-1.5 px-3 py-2.5 rounded-xl border text-xs font-semibold transition-colors
            ${recursive ? 'bg-brand-50 border-brand-200 text-brand-600' : 'bg-gray-50 border-gray-200 text-gray-500 hover:text-gray-700'}`}
          title="Chercher les images dans toute l'arborescence du dossier courant">
          <Search className="w-3.5 h-3.5" /> Recherche récursive
        </button>
        <button onClick={() => load({ reset: true })} title="Rafraîchir"
          className="buckets-tool px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl hover:bg-gray-100 transition-colors">
          <RefreshCw className={`w-4 h-4 text-gray-500 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {/* ── Fil d'Ariane ── */}
      <div className="buckets-path flex flex-wrap items-center gap-1 text-xs font-mono text-gray-500">
        <button onClick={() => setPrefix('')} className="flex items-center gap-1 hover:text-brand-600">
          <Database className="w-3.5 h-3.5" /> {bucket || '—'}
        </button>
        {breadcrumbs(prefix).map(crumb => (
          <span key={crumb.prefix} className="flex items-center gap-1">
            <ChevronRight className="w-3 h-3 text-gray-300" />
            <button onClick={() => setPrefix(crumb.prefix)} className="hover:text-brand-600">{crumb.label}</button>
          </span>
        ))}
        {recursive && <span className="ml-1 text-brand-600 font-sans">(toute l'arborescence)</span>}
      </div>

      {/* ── Filtre par plateforme ── */}
      <div className="seg flex gap-1 p-1 bg-gray-50 border border-gray-200 rounded-xl">
        {PLATFORM_FILTERS.map(f => {
          const count = f.id === 'all'
            ? listing.images.length
            : listing.images.filter(i => i.platform === f.id).length
          return (
            <button key={f.id} onClick={() => setPlatform(f.id)} aria-pressed={platform === f.id}
              className={`flex-1 py-1.5 rounded-lg text-[11px] font-semibold transition-colors
                ${platform === f.id ? 'bg-white text-brand-600 shadow-card' : 'text-gray-400 hover:text-gray-600'}`}>
              {f.label} ({count})
            </button>
          )
        })}
      </div>

      {error && (
        <div className="buckets-error flex items-center gap-2 px-3 py-2 bg-red-50 border border-red-100 rounded-lg text-xs text-red-500">
          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" /> {error}
        </div>
      )}

      {/* ── Dossiers + images ── */}
      <div className="buckets-list max-h-80 overflow-auto rounded-xl border border-gray-200 divide-y divide-gray-100">
        {prefix && !recursive && (
          <button onClick={() => setPrefix(breadcrumbs(prefix).slice(-2, -1)[0]?.prefix || '')}
            className="buckets-folder w-full flex items-center gap-2 px-3 py-2 text-xs text-gray-500 hover:bg-gray-50">
            <Home className="w-3.5 h-3.5" /> ..
          </button>
        )}
        {!recursive && listing.folders.map(folder => (
          <button key={folder} onClick={() => openFolder(folder)}
            className="buckets-folder w-full flex items-center gap-2 px-3 py-2 text-xs text-gray-700 hover:bg-gray-50">
            <Folder className="w-3.5 h-3.5 text-amber-400" />
            <span className="font-mono truncate">{folderLabel(folder)}/</span>
          </button>
        ))}

        {selectableVisible.length > 0 && (
          <label className="buckets-all flex items-center gap-2.5 px-3 py-2 text-[11px] text-gray-500 bg-gray-50/70 cursor-pointer">
            <input type="checkbox" checked={allVisibleSelected} onChange={toggleAllVisible} className="accent-brand-500" />
            Sélectionner les {selectableVisible.length} image(s) migrable(s) affichée(s)
          </label>
        )}

        {visibleImages.map(img => {
          const id = selectionId(img)
          const check = checks[id]
          const meta = PLATFORMS[img.platform] || {}
          return (
            <div key={id} className={`buckets-row px-3 py-2 text-xs ${selectedIds.has(id) ? 'is-selected bg-brand-50/50' : ''} ${img.migratable ? '' : 'is-blocked'}`}>
              <div className="buckets-line flex items-center gap-2.5">
                <input type="checkbox" checked={selectedIds.has(id)} disabled={!img.migratable}
                  onChange={() => toggle(img)} className="accent-brand-500 disabled:opacity-30" />
                <HardDrive className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
                <span className={`buckets-name font-mono truncate flex-1 ${img.migratable ? 'text-gray-700' : 'text-gray-400 line-through'}`}
                  title={img.key}>
                  {recursive ? img.key.slice(prefix.length) : img.name}
                </span>
                <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold ${meta.cls || ''}`}>
                  {meta.label || img.platform}{img.vm_id ? ` #${img.vm_id}` : ''}
                </span>
                {isArchiveFormat(img.format) && (
                  <span className="tag tag-plain px-1.5 py-0.5 rounded border text-[10px] font-semibold text-gray-600 bg-gray-50 border-gray-200"
                    title="Archive de VM : le disque de démarrage sera extrait">
                    {FORMAT_LABELS[img.format]}
                  </span>
                )}
                <span className="buckets-size text-gray-400 w-16 text-right">{formatSize(img.size)}</span>
                {img.migratable && (
                  <button onClick={() => runPreflight(img)} title="Pré-vérifier l'en-tête de l'image"
                    className="buckets-check p-1 rounded hover:bg-gray-100">
                    {check?.loading ? <Loader2 className="w-3.5 h-3.5 animate-spin text-gray-400" />
                      : check?.compatible === true ? <ShieldCheck className="tone-ok w-3.5 h-3.5 text-brand-500" />
                        : check?.compatible === false || check?.error ? <ShieldAlert className="is-refused w-3.5 h-3.5 text-red-500" />
                          : <ShieldCheck className="w-3.5 h-3.5 text-gray-300" />}
                  </button>
                )}
              </div>
              {!img.migratable && <p className="buckets-note mt-1 ml-7 text-[11px] text-gray-400">{img.reason}</p>}
              {check?.error && <p className="buckets-note mt-1 ml-7 text-[11px] text-red-500">{check.error}</p>}
              {check?.report && (
                <p className={`buckets-note mt-1 ml-7 text-[11px] ${check.compatible ? 'tone-ok text-brand-600' : 'text-red-500'}`}>
                  {check.compatible
                    ? `Compatible — ${describePreflight(check.report)}`
                    : check.report.checks.filter(c => c.level === 'error').map(c => c.message).join(' ')}
                </p>
              )}
            </div>
          )
        })}

        {!loading && listing.folders.length === 0 && visibleImages.length === 0 && (
          <p className="buckets-empty px-3 py-4 text-xs text-gray-400 text-center">
            Aucune image VMware (.vmdk, .ova) ou Proxmox / KVM (.qcow2, vzdump) {recursive ? 'dans cette arborescence' : 'dans ce dossier'}.
          </p>
        )}
        {loading && (
          <p className="buckets-empty px-3 py-3 text-xs text-gray-400 flex items-center justify-center gap-1.5">
            <Loader2 className="w-3.5 h-3.5 animate-spin" /> Exploration…
          </p>
        )}
      </div>

      {listing.nextToken && !loading && (
        <button onClick={() => load({ reset: false })} className="buckets-more w-full text-[11px] text-brand-600 hover:underline">
          Charger la suite…
        </button>
      )}

      {/* ── Sélection (multi-buckets) ── */}
      {selected.length > 0 && (
        <div className="buckets-picked rounded-xl border border-brand-100 bg-brand-50/40 p-3 space-y-2">
          <div className="buckets-picked-head flex items-center justify-between text-xs">
            <span className="font-semibold text-brand-700">
              {selected.length} image(s) sélectionnée(s) · {formatSize(selected.reduce((t, s) => t + (s.size || 0), 0))}
            </span>
            <div className="flex gap-3">
              <button onClick={preflightSelection} className="text-brand-600 hover:underline">Pré-vérifier la sélection</button>
              <button onClick={() => onChange([])} className="text-gray-500 hover:underline">Vider</button>
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {selected.map(img => {
              const rejected = checks[selectionId(img)]?.compatible === false
              return (
              <span key={selectionId(img)}
                title={rejected ? 'Pré-vérification : image incompatible (la migration sera refusée)' : img.key}
                className={`buckets-chip ${rejected ? 'is-refused' : ''} inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border text-[11px] font-mono
                  ${rejected ? 'bg-red-50 border-red-200 text-red-600' : 'bg-white border-gray-200 text-gray-600'}`}>
                <span className="text-gray-400">{img.bucket}/</span>{img.name}
                <button onClick={() => toggle(img)} className="text-gray-400 hover:text-red-500"><X className="w-3 h-3" /></button>
              </span>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

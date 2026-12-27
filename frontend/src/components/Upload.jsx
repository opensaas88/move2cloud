/**
 * Upload — Composant d'upload d'images disque (.vmdk, .qcow2) ou d'archives de
 * VM (.ova VMware, sauvegardes Proxmox vzdump .vma[.zst|.gz|.lzo]) vers
 * OVHcloud Object Storage.
 *
 * Architecture d'upload :
 *   - Fichiers < 5 Go : URL pré-signée PUT simple
 *   - Fichiers > 5 Go : Upload multipart (parties de 100 Mo)
 *
 * Le fichier est envoyé DIRECTEMENT du navigateur à OVH Object Storage
 * (API S3-compatible), sans jamais transiter par le backend FastAPI.
 * Cela évite les problèmes de mémoire (OOM) pour les gros fichiers.
 */

import { useState, useRef, useCallback } from 'react'
import {
  Upload as UploadIcon, HardDrive, X, FileCheck,
  AlertTriangle, ArrowUpFromLine
} from 'lucide-react'
import {
  getPresignedUrl, initMultipartUpload, completeMultipartUpload,
  abortMultipartUpload, refreshMultipartUrls, uploadToS3Direct, uploadMultipart
} from '../api/client'
import { formatSize, formatSpeed, formatDuration } from '../utils/format'
import { DISK_ACCEPT, FORMAT_LABELS, diskFormatOf, validateDiskFileName } from '../utils/disk'

// Seuil pour basculer en multipart (5 Go)
const MULTIPART_THRESHOLD = 5 * 1024 * 1024 * 1024
// Taille d'une partie multipart (100 Mo)
const CHUNK_SIZE = 100 * 1024 * 1024

export default function UploadPanel({ onFileUploaded }) {
  // ── État ───────────────────────────────────
  const [file, setFile] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('idle') // idle | uploading | done | error
  const [error, setError] = useState('')
  const [s3Key, setS3Key] = useState('')
  const [dragOver, setDragOver] = useState(false)
  const [speed, setSpeed] = useState(0)   // octets/seconde
  const [eta, setEta] = useState(null)     // secondes restantes

  const fileInputRef = useRef(null)
  const abortControllerRef = useRef(null)
  // Référence du multipart en cours (pour pouvoir l'annuler côté serveur)
  const multipartRef = useRef(null)
  // Suivi du débit (instant de départ pour calculer vitesse + ETA)
  const startTimeRef = useRef(0)

  // Met à jour la progression + estime le débit et le temps restant
  const updateProgress = (pct) => {
    setProgress(pct)
    if (!file || !startTimeRef.current) return
    const elapsed = (Date.now() - startTimeRef.current) / 1000
    if (elapsed <= 0) return
    const sent = (pct / 100) * file.size
    const bps = sent / elapsed
    setSpeed(bps)
    setEta(bps > 0 ? (file.size - sent) / bps : null)
  }

  // ── Gestion du drag & drop ────────────────
  const handleDragOver = useCallback((e) => {
    e.preventDefault()
    setDragOver(true)
  }, [])

  const handleDragLeave = useCallback((e) => {
    e.preventDefault()
    setDragOver(false)
  }, [])

  // Accepte le fichier s'il est valide (format + nom), sinon affiche l'erreur.
  const acceptFile = useCallback((candidate) => {
    if (!candidate) return
    const problem = validateDiskFileName(candidate.name)
    if (problem) {
      setError(problem)
      return
    }
    setFile(candidate)
    setStatus('idle')
    setError('')
  }, [])

  const handleDrop = useCallback((e) => {
    e.preventDefault()
    setDragOver(false)
    acceptFile(e.dataTransfer.files[0])
  }, [acceptFile])

  // ── Sélection de fichier via input ────────
  const handleFileSelect = (e) => acceptFile(e.target.files[0])

  // ── Annulation de l'upload ────────────────
  const handleCancel = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
    }
    // Annuler aussi le multipart côté serveur pour ne pas laisser
    // de parties orphelines facturées dans le bucket.
    if (multipartRef.current) {
      const { s3_key, upload_id } = multipartRef.current
      abortMultipartUpload(s3_key, upload_id).catch(() => { /* best-effort */ })
      multipartRef.current = null
    }
    setUploading(false)
    setStatus('idle')
    setProgress(0)
  }

  // ── Upload principal ──────────────────────
  const handleUpload = async () => {
    if (!file) return

    setUploading(true)
    setStatus('uploading')
    setProgress(0)
    setSpeed(0)
    setEta(null)
    setError('')
    startTimeRef.current = Date.now()
    abortControllerRef.current = new AbortController()

    try {
      const isMultipart = file.size > MULTIPART_THRESHOLD
      // Clé S3 effective renvoyée par le backend (évite la course d'état React)
      let resultKey

      if (isMultipart) {
        // ── Mode Multipart (> 5 Go) ──────────
        const initRes = await initMultipartUpload(file.name, file.size)
        const { upload_id, s3_key, part_urls } = initRes.data
        // Mémoriser pour pouvoir annuler côté serveur en cas d'abandon
        multipartRef.current = { s3_key, upload_id }

        const parts = await uploadMultipart(
          file, part_urls, CHUNK_SIZE,
          (pct) => updateProgress(pct),
          abortControllerRef.current,
          4,
          // Rafraîchir les URLs si elles expirent en cours de transfert
          async () => {
            const res = await refreshMultipartUrls(s3_key, upload_id, part_urls.length)
            return res.data.part_urls
          },
        )

        await completeMultipartUpload(s3_key, upload_id, parts)
        multipartRef.current = null
        resultKey = s3_key
      } else {
        // ── Mode Simple PUT (< 5 Go) ─────────
        const urlRes = await getPresignedUrl(file.name)
        const { upload_url, s3_key } = urlRes.data

        await uploadToS3Direct(
          upload_url, file,
          (pct) => updateProgress(pct),
          abortControllerRef.current
        )
        resultKey = s3_key
      }

      // Succès !
      setS3Key(resultKey)
      setStatus('done')
      setProgress(100)
      onFileUploaded?.({
        s3Key: resultKey || `vmdk-uploads/${file.name}`,
        fileName: file.name,
        fileSize: file.size,
      })

    } catch (err) {
      if (err.name === 'CanceledError' || err.code === 'ERR_CANCELED') {
        setStatus('idle')
        setProgress(0)
      } else {
        console.error('Erreur upload :', err)
        setStatus('error')
        let msg = 'Erreur inconnue lors de l\'upload'
        if (err.message === 'Network Error' || err.code === 'ERR_NETWORK') {
          msg = 'Erreur réseau : le bucket OVH Object Storage a peut-être un problème de CORS. '
              + 'Retournez dans Configuration et cliquez "Sauvegarder & Tester" pour configurer le CORS automatiquement.'
        } else if (err.response?.status === 403) {
          msg = 'Accès refusé par Object Storage (403). Vérifiez les droits de votre Access Key.'
        } else if (err.response?.status === 400) {
          msg = err.response?.data?.detail || 'Requête invalide (400).'
        } else if (err.response?.data?.detail) {
          msg = err.response.data.detail
        } else if (err.message) {
          msg = err.message
        }
        setError(msg)
      }
    } finally {
      setUploading(false)
    }
  }

  // ── Réinitialiser ─────────────────────────
  const handleReset = () => {
    setFile(null)
    setStatus('idle')
    setProgress(0)
    setError('')
    setS3Key('')
  }

  return (
    <div className={`step-upload ${file ? 'has-file' : ''} card p-6 sm:p-7 space-y-4 animate-slide-up`}>
      {/* ── Zone de drop ──────────────────────── */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => !file && fileInputRef.current?.click()}
        className={`upload-zone ${dragOver ? 'is-over' : ''} relative border-2 border-dashed rounded-2xl p-10 text-center
          transition-all duration-300 cursor-pointer group
          ${dragOver
            ? 'border-brand-400 bg-brand-50 scale-[1.01]'
            : file
              ? 'border-gray-200 bg-gray-50'
              : 'border-gray-200 bg-gray-50/50 hover:border-brand-300 hover:bg-brand-50/40'
          }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept={DISK_ACCEPT}
          onChange={handleFileSelect}
          className="hidden"
        />

        {!file ? (
          /* ── État vide : invitation au drop ── */
          <div className="space-y-3">
            <div className="upload-icon icon-badge w-14 h-14 bg-white border border-gray-200 mx-auto
              group-hover:bg-brand-50 group-hover:border-brand-200 transition-all duration-300 shadow-card">
              <ArrowUpFromLine className="w-6 h-6 text-gray-400 group-hover:text-brand-500 transition-colors" />
            </div>
            <div>
              <p className="upload-title text-sm font-semibold text-gray-700">
                Glissez votre fichier <span className="text-brand-600 font-mono">.vmdk</span>,{' '}
                <span className="text-brand-600 font-mono">.qcow2</span>,{' '}
                <span className="text-brand-600 font-mono">.ova</span> ou{' '}
                <span className="text-brand-600 font-mono">vzdump .vma</span> ici
              </p>
              <p className="upload-sub text-xs text-gray-400 mt-1">
                ou cliquez pour parcourir — Upload direct vers OVH Object Storage
              </p>
            </div>
          </div>
        ) : (
          /* ── Fichier sélectionné ─────────── */
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="upload-disk icon-badge w-11 h-11 bg-brand-50 border border-brand-100">
                <HardDrive className="w-5 h-5 text-brand-500" />
              </div>
              <div className="text-left">
                <p className="upload-name text-sm font-semibold text-gray-900 font-mono">{file.name}</p>
                <p className="upload-meta text-xs text-gray-400">
                  <span className="font-semibold text-gray-500">{FORMAT_LABELS[diskFormatOf(file.name)]}</span>
                  {' · '}{formatSize(file.size)}
                  {file.size > MULTIPART_THRESHOLD
                    ? ' — Upload multipart activé'
                    : ' — Upload direct PUT'}
                </p>
              </div>
            </div>

            {status === 'idle' && (
              <button onClick={(e) => { e.stopPropagation(); handleReset() }}
                className="upload-clear p-1.5 rounded-lg hover:bg-gray-100 text-gray-400 hover:text-gray-600 transition-colors">
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        )}
      </div>

      {/* ── Barre de progression ──────────────── */}
      {(status === 'uploading' || status === 'done') && (
        <div className="upload-progress space-y-2">
          <div className="upload-state flex items-center justify-between text-xs">
            <span className="text-gray-500 font-medium">
              {status === 'done' ? 'Upload terminé' : `Upload en cours… ${progress}%`}
            </span>
            {status === 'uploading' && (
              <button onClick={handleCancel}
                className="cfg-btn text-red-500 hover:text-red-600 font-medium transition-colors">
                Annuler
              </button>
            )}
          </div>
          <div className="upload-bar h-2 bg-gray-100 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ease-out
                ${status === 'done' ? 'tone-ok bg-brand-500' : 'is-running bg-gradient-to-r from-accent-500 to-accent-400'}`}
              style={{ width: `${progress}%` }}
            />
          </div>
          {/* Débit + temps restant estimé */}
          {status === 'uploading' && speed > 0 && (
            <div className="upload-rate flex items-center justify-between text-[11px] text-gray-400">
              <span>{formatSpeed(speed)}</span>
              <span>~{formatDuration(eta)} restant</span>
            </div>
          )}
        </div>
      )}

      {/* ── Message d'erreur ──────────────────── */}
      {error && (
        <div className="upload-note flex items-start gap-2 px-3.5 py-2.5 bg-red-50 border border-red-100
          rounded-xl text-xs text-red-600">
          <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* ── Succès ────────────────────────────── */}
      {status === 'done' && (
        <div className="upload-note tone-ok flex items-center gap-2 px-3.5 py-2.5 bg-brand-50 border border-brand-100
          rounded-xl text-xs text-brand-700">
          <FileCheck className="w-3.5 h-3.5 flex-shrink-0" />
          <span className="font-mono">{s3Key || `vmdk-uploads/${file?.name}`}</span>
        </div>
      )}

      {/* ── Bouton d'upload ───────────────────── */}
      {file && status === 'idle' && (
        <button
          onClick={handleUpload}
          disabled={uploading}
          className="btn-cta w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
            bg-brand-500 text-white shadow-card
            hover:bg-brand-600 hover:shadow-card-hover active:scale-[0.99] disabled:opacity-50"
        >
          <span className="flex items-center justify-center gap-2">
            <UploadIcon className="w-4 h-4" />
            Uploader vers OVH Object Storage
          </span>
        </button>
      )}
    </div>
  )
}

/**
 * Upload — Composant d'upload de fichiers VMDK vers OVHcloud Object Storage.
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
  AlertTriangle, Loader2, ArrowUpFromLine
} from 'lucide-react'
import {
  getPresignedUrl, initMultipartUpload, completeMultipartUpload,
  uploadToS3Direct, uploadMultipart, listS3Objects
} from '../api/client'

// Seuil pour basculer en multipart (5 Go)
const MULTIPART_THRESHOLD = 5 * 1024 * 1024 * 1024
// Taille d'une partie multipart (100 Mo)
const CHUNK_SIZE = 100 * 1024 * 1024

/** Formater une taille en octets en unité lisible */
function formatSize(bytes) {
  if (bytes === 0) return '0 o'
  const units = ['o', 'Ko', 'Mo', 'Go', 'To']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`
}

export default function UploadPanel({ onFileUploaded }) {
  // ── État ───────────────────────────────────
  const [file, setFile] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('idle') // idle | uploading | done | error
  const [error, setError] = useState('')
  const [s3Key, setS3Key] = useState('')
  const [dragOver, setDragOver] = useState(false)

  const fileInputRef = useRef(null)
  const abortControllerRef = useRef(null)

  // ── Gestion du drag & drop ────────────────
  const handleDragOver = useCallback((e) => {
    e.preventDefault()
    setDragOver(true)
  }, [])

  const handleDragLeave = useCallback((e) => {
    e.preventDefault()
    setDragOver(false)
  }, [])

  const handleDrop = useCallback((e) => {
    e.preventDefault()
    setDragOver(false)
    const droppedFile = e.dataTransfer.files[0]
    if (droppedFile && droppedFile.name.toLowerCase().endsWith('.vmdk')) {
      setFile(droppedFile)
      setStatus('idle')
      setError('')
    } else {
      setError('Seuls les fichiers .vmdk sont acceptés.')
    }
  }, [])

  // ── Sélection de fichier via input ────────
  const handleFileSelect = (e) => {
    const selected = e.target.files[0]
    if (selected) {
      setFile(selected)
      setStatus('idle')
      setError('')
    }
  }

  // ── Annulation de l'upload ────────────────
  const handleCancel = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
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
    setError('')
    abortControllerRef.current = new AbortController()

    try {
      const isMultipart = file.size > MULTIPART_THRESHOLD

      if (isMultipart) {
        // ── Mode Multipart (> 5 Go) ──────────
        console.log(`Upload multipart : ${file.name} (${formatSize(file.size)})`)

        // 1. Initialiser le multipart
        const initRes = await initMultipartUpload(file.name, file.size)
        const { upload_id, s3_key, part_urls } = initRes.data

        // 2. Uploader chaque partie
        const parts = await uploadMultipart(
          file, part_urls, CHUNK_SIZE,
          (pct) => setProgress(pct),
          abortControllerRef.current
        )

        // 3. Finaliser le multipart
        await completeMultipartUpload(s3_key, upload_id, parts)
        setS3Key(s3_key)

      } else {
        // ── Mode Simple PUT (< 5 Go) ─────────
        console.log(`Upload simple : ${file.name} (${formatSize(file.size)})`)

        // 1. Obtenir l'URL pré-signée
        const urlRes = await getPresignedUrl(file.name)
        const { upload_url, s3_key } = urlRes.data

        // 2. Uploader directement vers S3
        await uploadToS3Direct(
          upload_url, file,
          (pct) => setProgress(pct),
          abortControllerRef.current
        )
        setS3Key(s3_key)
      }

      // Succès !
      setStatus('done')
      setProgress(100)
      onFileUploaded?.({ s3Key: s3Key || `vmdk-uploads/${file.name}`, fileName: file.name, fileSize: file.size })

    } catch (err) {
      if (err.name === 'CanceledError' || err.code === 'ERR_CANCELED') {
        setStatus('idle')
        setProgress(0)
      } else {
        console.error('Erreur upload :', err)
        setStatus('error')
        // Message d'erreur plus précis selon le type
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
    <div className="space-y-4 animate-slide-up">
      {/* ── Zone de drop ──────────────────────── */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => !file && fileInputRef.current?.click()}
        className={`relative border-2 border-dashed rounded-xl p-8 text-center
          transition-all duration-300 cursor-pointer group
          ${dragOver
            ? 'border-accent-400 bg-accent-500/5 scale-[1.01]'
            : file
              ? 'border-white/[0.06] bg-surface-900/30'
              : 'border-white/[0.06] bg-surface-900/20 hover:border-white/10 hover:bg-surface-900/40'
          }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".vmdk"
          onChange={handleFileSelect}
          className="hidden"
        />

        {!file ? (
          /* ── État vide : invitation au drop ── */
          <div className="space-y-3">
            <div className="w-14 h-14 rounded-2xl bg-white/[0.03] border border-white/[0.06]
              flex items-center justify-center mx-auto group-hover:bg-accent-500/5
              group-hover:border-accent-500/20 transition-all duration-300">
              <ArrowUpFromLine className="w-6 h-6 text-gray-500 group-hover:text-accent-400 transition-colors" />
            </div>
            <div>
              <p className="text-sm font-medium text-gray-300">
                Glissez votre fichier <span className="text-accent-400 font-mono">.vmdk</span> ici
              </p>
              <p className="text-xs text-gray-600 mt-1">
                ou cliquez pour parcourir — Upload direct vers OVH Object Storage
              </p>
            </div>
          </div>
        ) : (
          /* ── Fichier sélectionné ─────────── */
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-accent-500/10 flex items-center justify-center">
                <HardDrive className="w-5 h-5 text-accent-400" />
              </div>
              <div className="text-left">
                <p className="text-sm font-medium text-gray-200 font-mono">{file.name}</p>
                <p className="text-xs text-gray-500">
                  {formatSize(file.size)}
                  {file.size > MULTIPART_THRESHOLD
                    ? ' — Upload multipart activé'
                    : ' — Upload direct PUT'
                  }
                </p>
              </div>
            </div>

            {status === 'idle' && (
              <button onClick={(e) => { e.stopPropagation(); handleReset() }}
                className="p-1.5 rounded-lg hover:bg-white/5 text-gray-500 hover:text-gray-300 transition-colors">
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        )}
      </div>

      {/* ── Barre de progression ──────────────── */}
      {(status === 'uploading' || status === 'done') && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-gray-400">
              {status === 'done' ? 'Upload terminé' : `Upload en cours… ${progress}%`}
            </span>
            {status === 'uploading' && (
              <button onClick={handleCancel}
                className="text-red-400 hover:text-red-300 transition-colors">
                Annuler
              </button>
            )}
          </div>
          <div className="h-1.5 bg-surface-900 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ease-out
                ${status === 'done' ? 'bg-emerald-500' : 'bg-gradient-to-r from-accent-600 to-accent-400'}`}
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      )}

      {/* ── Message d'erreur ──────────────────── */}
      {error && (
        <div className="flex items-start gap-2 px-3 py-2.5 bg-red-400/5 border border-red-400/10
          rounded-lg text-xs text-red-400">
          <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* ── Succès ────────────────────────────── */}
      {status === 'done' && (
        <div className="flex items-center gap-2 px-3 py-2.5 bg-emerald-400/5 border border-emerald-400/10
          rounded-lg text-xs text-emerald-400">
          <FileCheck className="w-3.5 h-3.5 flex-shrink-0" />
          <span className="font-mono">{s3Key || `vmdk-uploads/${file?.name}`}</span>
        </div>
      )}

      {/* ── Bouton d'upload ───────────────────── */}
      {file && status === 'idle' && (
        <button
          onClick={handleUpload}
          className="btn-glow w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
            bg-gradient-to-r from-accent-600 to-accent-500 text-white
            hover:from-accent-500 hover:to-accent-400 active:scale-[0.99]"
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

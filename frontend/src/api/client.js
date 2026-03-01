/**
 * Client API — Couche d'abstraction pour les appels au backend FastAPI.
 * Centralise la gestion des erreurs et la configuration des requêtes.
 */

import axios from 'axios'

// Base URL : en dev, Vite proxy vers localhost:8000
const API_BASE = '/api'

const api = axios.create({
  baseURL: API_BASE,
  timeout: 30000, // 30s pour les requêtes classiques
  headers: { 'Content-Type': 'application/json' },
})

// ──────────────────────────────────────────────
//  Settings (Configuration des credentials)
// ──────────────────────────────────────────────

/** Sauvegarder les credentials S3 */
export const saveS3Credentials = (creds) =>
  api.post('/settings/s3', creds)

/** Sauvegarder les credentials OVH */
export const saveOVHCredentials = (creds) =>
  api.post('/settings/ovh', creds)

/** Récupérer l'état de la configuration */
export const getConfigStatus = () =>
  api.get('/settings/status')

/** Tester la connexion S3 */
export const testS3Connection = () =>
  api.post('/settings/test/s3')

/** Tester la connexion OVH */
export const testOVHConnection = () =>
  api.post('/settings/test/ovh')

// ──────────────────────────────────────────────
//  S3 Upload (URLs pré-signées)
// ──────────────────────────────────────────────

/** Générer une URL pré-signée PUT (fichiers < 5 Go) */
export const getPresignedUrl = (filename, contentType = 'application/octet-stream') =>
  api.post('/s3/presigned-url', { filename, content_type: contentType })

/** Initialiser un upload multipart (fichiers > 5 Go) */
export const initMultipartUpload = (filename, fileSize) =>
  api.post('/s3/multipart/init', {
    filename,
    file_size: fileSize,
    content_type: 'application/octet-stream',
  })

/** Finaliser un upload multipart */
export const completeMultipartUpload = (s3Key, uploadId, parts) =>
  api.post('/s3/multipart/complete', {
    s3_key: s3Key,
    upload_id: uploadId,
    parts,
  })

/** Annuler un upload multipart */
export const abortMultipartUpload = (s3Key, uploadId) =>
  api.post(`/s3/multipart/abort?s3_key=${s3Key}&upload_id=${uploadId}`)

/** Lister les fichiers VMDK dans S3 */
export const listS3Objects = () =>
  api.get('/s3/objects')

/** Récupérer la config d'upload */
export const getUploadConfig = () =>
  api.get('/s3/config')

// ──────────────────────────────────────────────
//  Conversion (VMDK → QCOW2 → Glance)
// ──────────────────────────────────────────────

/** Lancer une conversion */
export const startConversion = (s3Key, imageName, minDiskGb = 0, minRamMb = 0, diskBus = 'scsi', osType = 'linux') =>
  api.post('/conversion/start', {
    s3_key: s3Key,
    image_name: imageName,
    min_disk_gb: minDiskGb,
    min_ram_mb: minRamMb,
    disk_bus: diskBus,
    os_type: osType,
  })

/** Récupérer le statut d'une tâche */
export const getTaskStatus = (taskId) =>
  api.get(`/conversion/tasks/${taskId}`)

/** Lister toutes les tâches */
export const listTasks = () =>
  api.get('/conversion/tasks')

/** Lister les flavors OVHcloud disponibles */
export const listFlavors = () =>
  api.get('/conversion/flavors')

// ──────────────────────────────────────────────
//  Upload direct vers S3 (depuis le navigateur)
// ──────────────────────────────────────────────

/**
 * Upload un fichier vers S3 via une URL pré-signée PUT.
 * Le fichier est envoyé DIRECTEMENT à S3 sans passer par le backend.
 *
 * @param {string} presignedUrl - URL pré-signée S3
 * @param {File} file - Objet File du navigateur
 * @param {Function} onProgress - Callback (pourcentage 0-100)
 * @param {AbortController} abortController - Pour annuler l'upload
 */
export const uploadToS3Direct = (presignedUrl, file, onProgress, abortController) =>
  axios.put(presignedUrl, file, {
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
    signal: abortController?.signal,
    onUploadProgress: (event) => {
      if (event.total) {
        const pct = Math.round((event.loaded / event.total) * 100)
        onProgress?.(pct)
      }
    },
  })

/**
 * Upload multipart : envoie chaque partie vers S3 séquentiellement.
 * Retourne la liste des { PartNumber, ETag } pour la finalisation.
 *
 * @param {File} file - Fichier à uploader
 * @param {string[]} partUrls - URLs pré-signées pour chaque partie
 * @param {number} chunkSize - Taille de chaque partie en octets
 * @param {Function} onProgress - Callback (pourcentage global 0-100)
 * @param {AbortController} abortController - Pour annuler
 */
export const uploadMultipart = async (file, partUrls, chunkSize, onProgress, abortController) => {
  const parts = []
  const totalSize = file.size
  let uploaded = 0

  for (let i = 0; i < partUrls.length; i++) {
    const start = i * chunkSize
    const end = Math.min(start + chunkSize, totalSize)
    const chunk = file.slice(start, end)

    const response = await axios.put(partUrls[i], chunk, {
      headers: { 'Content-Type': 'application/octet-stream' },
      signal: abortController?.signal,
      onUploadProgress: (event) => {
        const currentUploaded = uploaded + event.loaded
        const pct = Math.round((currentUploaded / totalSize) * 100)
        onProgress?.(pct)
      },
    })

    // Récupérer l'ETag depuis les headers de la réponse S3
    const etag = response.headers.etag || response.headers['etag']
    parts.push({
      PartNumber: i + 1,
      ETag: etag,
    })

    uploaded += (end - start)
  }

  return parts
}

export default api

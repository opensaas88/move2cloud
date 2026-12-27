/**
 * Client API — Couche d'abstraction pour les appels au backend FastAPI.
 * Centralise la gestion des erreurs et la configuration des requêtes.
 */

import axios from 'axios'

// Base URL : en dev, le proxy Vite relaie /api vers backend:8000 (réseau Docker)
const API_BASE = '/api'

const api = axios.create({
  baseURL: API_BASE,
  timeout: 30000, // 30s pour les requêtes classiques
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true, // envoyer le cookie de session (auth GitHub)
})

// ──────────────────────────────────────────────
//  Authentification (GitHub OAuth ou comptes locaux)
// ──────────────────────────────────────────────

/** Indique si la connexion GitHub est activée côté serveur */
export const getAuthConfig = () =>
  api.get('/auth/config')

/** Connexion par identifiant / mot de passe (comptes locaux du serveur) */
export const loginLocal = (username, password) =>
  api.post('/auth/login', { username, password })

/** Récupérer l'utilisateur connecté (401 si non authentifié) */
export const getCurrentUser = () =>
  api.get('/auth/me')

/** Se déconnecter */
export const logout = () =>
  api.post('/auth/logout')

/** URL de démarrage de la connexion GitHub (redirection pleine page) */
export const githubLoginUrl = () => `${API_BASE}/auth/github/login`

// ──────────────────────────────────────────────
//  Système (volumétrie du disque de conversion)
// ──────────────────────────────────────────────

/**
 * Volumétrie du répertoire de travail (TEMP_DIR). Avec `sources`, le serveur
 * calcule aussi le besoin de ces migrations (`needed_bytes`), avec la règle
 * de son pré-vol. Paramètres répétés `name=…&size=…` (pas `name[]=`).
 * @param {Array<{name: string, size: number}>} [sources]
 */
export const getSystemStorage = (sources = []) => {
  const params = new URLSearchParams()
  for (const s of sources) {
    params.append('name', s.name)
    params.append('size', String(s.size))
  }
  const query = params.toString()
  return api.get(`/system/storage${query ? `?${query}` : ''}`)
}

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

/** Déconnexion : effacer les identifiants du profil actif (pour les resaisir) */
export const disconnectCredentials = () =>
  api.post('/settings/disconnect')

/** Tester la connexion S3 */
export const testS3Connection = () =>
  api.post('/settings/test/s3')

/** Tester la connexion OVH */
export const testOVHConnection = () =>
  api.post('/settings/test/ovh')

// ──────────────────────────────────────────────
//  Profils clients (multi-tenant MSP)
// ──────────────────────────────────────────────

/** Lister les profils clients (profil actif en tête) */
export const listProfiles = () =>
  api.get('/settings/profiles')

/** Créer (et activer) un profil client */
export const createProfile = (name) =>
  api.post('/settings/profiles', { name })

/** Activer un profil client existant */
export const selectProfile = (name) =>
  api.post('/settings/profiles/select', { name })

/** Supprimer un profil client */
export const deleteProfile = (name) =>
  api.delete(`/settings/profiles/${encodeURIComponent(name)}`)

// ──────────────────────────────────────────────
//  Notifications de fin de migration
// ──────────────────────────────────────────────

/** Récupérer l'état des notifications */
export const getNotificationStatus = () =>
  api.get('/settings/notifications')

/** Configurer les notifications (webhook + filtre + e-mails) */
export const saveNotifications = (config) =>
  api.post('/settings/notifications', config)

/** Envoyer une notification de test */
export const testNotification = () =>
  api.post('/settings/notifications/test')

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

/** Régénérer les URLs pré-signées des parties (URLs expirées) */
export const refreshMultipartUrls = (s3Key, uploadId, numParts) =>
  api.post('/s3/multipart/refresh-urls', {
    s3_key: s3Key,
    upload_id: uploadId,
    num_parts: numParts,
  })

/** Lister les images disque (.vmdk / .qcow2) dans S3 */
export const listS3Objects = () =>
  api.get('/s3/objects')

/** Récupérer la config d'upload */
export const getUploadConfig = () =>
  api.get('/s3/config')

// ──────────────────────────────────────────────
//  Conversion (VMDK / QCOW2 → QCOW2 → Glance)
// ──────────────────────────────────────────────

/** Lancer une conversion */
/**
 * Lancer une migration (source .vmdk ou .qcow2 → Glance).
 * @param {string} firmware - 'auto' (détection BIOS/UEFI), 'bios' ou 'uefi'
 * @param {string|null} bucket - bucket source (null = bucket configuré)
 * @param {string} guestPreparation - 'auto' (virt-v2v pour Windows), 'virt-v2v' ou 'none'
 */
export const startConversion = (s3Key, imageName, minDiskGb = 0, minRamMb = 0, diskBus = 'scsi', osType = 'linux', firmware = 'auto', bucket = null, guestPreparation = 'auto') =>
  api.post('/conversion/start', {
    s3_key: s3Key,
    image_name: imageName,
    min_disk_gb: minDiskGb,
    min_ram_mb: minRamMb,
    disk_bus: diskBus,
    os_type: osType,
    firmware,
    guest_preparation: guestPreparation,
    ...(bucket ? { bucket } : {}),
  })

/** Capacités du serveur pour la préparation de l'invité (virt-v2v, virtio-win…) */
export const getCapabilities = () => api.get('/conversion/capabilities')

// ──────────────────────────────────────────────
//  Explorateur de buckets (images VMware / Proxmox)
// ──────────────────────────────────────────────

/** Lister les buckets accessibles avec les credentials du profil actif */
export const listBuckets = () => api.get('/s3/buckets')

/**
 * Parcourir un bucket : sous-dossiers + images disque classées par plateforme.
 * @param {{bucket?: string, prefix?: string, recursive?: boolean, continuationToken?: string}} params
 */
export const browseBucket = ({ bucket, prefix = '', recursive = false, continuationToken } = {}) =>
  api.get('/s3/browse', {
    params: {
      ...(bucket ? { bucket } : {}),
      prefix,
      recursive,
      ...(continuationToken ? { continuation_token: continuationToken } : {}),
    },
  })

/** Pré-vérifier une image (en-tête lu à distance, sans téléchargement complet) */
export const preflightImage = (s3Key, bucket = null) =>
  api.post('/conversion/preflight', { s3_key: s3Key, ...(bucket ? { bucket } : {}) })

/** Récupérer le statut d'une tâche (polling de secours) */
export const getTaskStatus = (taskId) =>
  api.get(`/conversion/tasks/${taskId}`)

/** URL du flux SSE d'avancement d'une tâche (pour EventSource) */
export const taskEventsUrl = (taskId) =>
  `${API_BASE}/conversion/tasks/${taskId}/events`

/** URL du rapport de migration HTML (download=1 pour téléchargement) */
export const taskReportUrl = (taskId, download = false) =>
  `${API_BASE}/conversion/tasks/${taskId}/report${download ? '?download=1' : ''}`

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
 * Upload multipart : envoie les parties vers S3 EN PARALLÈLE (pool de workers).
 * Retourne la liste des { PartNumber, ETag } ordonnée pour la finalisation.
 *
 * La progression agrège les octets envoyés de toutes les parties en cours,
 * ce qui donne un pourcentage global fluide et précis.
 *
 * @param {File} file - Fichier à uploader
 * @param {string[]} partUrls - URLs pré-signées pour chaque partie
 * @param {number} chunkSize - Taille de chaque partie en octets
 * @param {Function} onProgress - Callback (pourcentage global 0-100)
 * @param {AbortController} abortController - Pour annuler
 * @param {number} concurrency - Nombre de parties envoyées simultanément
 * @param {Function} [onUrlsExpired] - Optionnel : async () => string[] renvoyant
 *        des URLs fraîches, appelé si une partie renvoie 403 (URL expirée).
 */
export const uploadMultipart = async (
  file, partUrls, chunkSize, onProgress, abortController, concurrency = 4, onUrlsExpired = null,
) => {
  const totalSize = file.size
  // Octets transférés par partie (pour agréger la progression globale)
  const partProgress = new Array(partUrls.length).fill(0)
  // ETags indexés par numéro de partie (préserve l'ordre malgré le parallélisme)
  const parts = new Array(partUrls.length)

  const reportProgress = () => {
    const loaded = partProgress.reduce((sum, n) => sum + n, 0)
    onProgress?.(Math.round((loaded / totalSize) * 100))
  }

  // Rafraîchissement des URLs expirées, coordonné une seule fois entre workers.
  let refreshPromise = null
  const ensureFreshUrls = async () => {
    if (!onUrlsExpired) return false
    if (!refreshPromise) refreshPromise = onUrlsExpired()
    const fresh = await refreshPromise
    fresh.forEach((url, idx) => { partUrls[idx] = url })
    return true
  }

  const putPart = async (i) => {
    const start = i * chunkSize
    const end = Math.min(start + chunkSize, totalSize)
    const chunk = file.slice(start, end)
    try {
      return await axios.put(partUrls[i], chunk, {
        headers: { 'Content-Type': 'application/octet-stream' },
        signal: abortController?.signal,
        onUploadProgress: (event) => {
          partProgress[i] = event.loaded
          reportProgress()
        },
      })
    } catch (err) {
      // URL expirée (403) → rafraîchir une fois puis ré-essayer cette partie
      if (err.response?.status === 403 && await ensureFreshUrls()) {
        refreshPromise = null
        return axios.put(partUrls[i], chunk, {
          headers: { 'Content-Type': 'application/octet-stream' },
          signal: abortController?.signal,
          onUploadProgress: (event) => {
            partProgress[i] = event.loaded
            reportProgress()
          },
        })
      }
      throw err
    }
  }

  // Index partagé : chaque worker récupère la prochaine partie à traiter.
  // `nextIndex++` est atomique en JS (mono-thread, pas d'await entre lecture
  // et incrément), donc pas de double-traitement d'une même partie.
  let nextIndex = 0
  const worker = async () => {
    while (nextIndex < partUrls.length) {
      const i = nextIndex++
      const response = await putPart(i)
      // Récupérer l'ETag depuis les headers de la réponse S3
      const etag = response.headers.etag || response.headers['etag']
      parts[i] = { PartNumber: i + 1, ETag: etag }
      partProgress[i] = Math.min((i + 1) * chunkSize, totalSize) - i * chunkSize
      reportProgress()
    }
  }

  const poolSize = Math.min(concurrency, partUrls.length)
  await Promise.all(Array.from({ length: poolSize }, () => worker()))

  return parts
}

export default api

/**
 * Volumétrie du disque de conversion — logique pure (testée unitairement).
 *
 * Les chiffres viennent de `GET /api/system/storage` : espace du répertoire
 * de travail (TEMP_DIR), espace encore réservé par les conversions en cours,
 * et besoin des sources choisies calculé par le serveur avec la règle de son
 * pré-vol (taille × 2,5, davantage pour une archive OVA / vzdump). Rien n'est
 * recalculé ici : l'écran prévient, le serveur reste la vraie garde.
 */

export const GIB = 1024 ** 3

const nf0 = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 })
const nf1 = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })

/**
 * Taille en Go, à la française : « 186 Go », « 4,2 Go », « 0,3 Go ».
 * Les espaces fines insécables d'Intl sont remplacées par des espaces
 * insécables simples, que toutes les polices système ont.
 * @param {number} bytes
 * @returns {string}
 */
export function formatGo(bytes) {
  const go = (bytes || 0) / GIB
  const abs = Math.abs(go)
  const text = (abs >= 10 || abs === 0 ? nf0 : nf1).format(abs)
  const sign = go < 0 && text !== '0' ? '\u2212' : '' // signe moins typographique
  return `${sign}${text.replace(/\u202f/g, '\u00a0')}\u00a0Go`
}

/** Facteur lisible : 2.5 → « 2,5 », 4 → « 4 ». */
export function formatFactor(factor) {
  return nf1.format(Math.round((factor || 0) * 10) / 10)
}

/**
 * Sources envisagées pour l'écran Conversion, d'après ce qu'il connaît déjà.
 *
 * @param {object} p
 * @param {'single'|'batch'|'browse'} p.mode
 * @param {string} p.selectedKey  clé saisie ou choisie (mode unitaire)
 * @param {string[]} p.selectedKeys  clés cochées (mode lot)
 * @param {Array<{key: string, bucket?: string, size?: number}>} p.browseSelection
 * @param {Array<{key: string, size: number}>} p.s3Objects  liste du bucket
 * @param {{s3Key: string, fileSize?: number}|null} p.uploadedFile  dernier upload
 * @returns {Array<{name: string, size: number|null}>}
 */
export function selectedSources({ mode, selectedKey, selectedKeys, browseSelection, s3Objects, uploadedFile }) {
  const sizeOf = (key) => {
    const obj = (s3Objects || []).find(o => o.key === key)
    if (obj && Number.isFinite(obj.size)) return obj.size
    if (uploadedFile && uploadedFile.s3Key === key && Number.isFinite(uploadedFile.fileSize)) {
      return uploadedFile.fileSize
    }
    return null
  }
  if (mode === 'single') {
    const key = (selectedKey || '').trim()
    return key ? [{ name: key, size: sizeOf(key) }] : []
  }
  if (mode === 'batch') {
    return (selectedKeys || []).map(key => ({ name: key, size: sizeOf(key) }))
  }
  return (browseSelection || []).map(item => ({
    name: item.key,
    size: Number.isFinite(item.size) ? item.size : null,
  }))
}

/** Libellé de la ligne « Source sélectionnée ». */
export function sourcesLabel(sources) {
  if (!sources.length) return null
  if (sources.length === 1) return sources[0].name.split('/').pop()
  return `Lot de ${sources.length} images`
}

/** Taille totale des sources, ou null si l'une d'elles est inconnue. */
export function totalSize(sources) {
  if (!sources.length || sources.some(s => !Number.isFinite(s.size))) return null
  return sources.reduce((t, s) => t + s.size, 0)
}

/**
 * Verdict de la carte « Disque de conversion ».
 *
 * - `none`         : aucune source choisie ;
 * - `unknown`      : taille d'une source inconnue, ou extension que le serveur
 *                    n'estime pas : texte neutre, le bouton reste actif ;
 * - `ok`           : besoin ≤ espace disponible ;
 * - `insufficient` : besoin > espace disponible → bouton Convertir désactivé.
 *
 * @param {object|null} storage  réponse de /api/system/storage
 * @param {Array<{name: string, size: number|null}>} sources
 * @returns {{status: 'none'|'unknown'|'ok'|'insufficient', needed: number|null, after: number|null}}
 */
export function storageVerdict(storage, sources) {
  if (!sources.length) return { status: 'none', needed: null, after: null }
  const size = totalSize(sources)
  const needed = storage?.needed_bytes
  if (!storage || size === null || !Number.isFinite(needed)
      || storage.sources_estimated !== sources.length) {
    return { status: 'unknown', needed: null, after: null }
  }
  const after = storage.available_bytes - needed
  return { status: after >= 0 ? 'ok' : 'insufficient', needed, after }
}

/**
 * Largeurs (en %) de la jauge : occupé, conversions en cours, besoin de la
 * migration choisie (borné à ce qui reste de la barre).
 */
export function gaugeSegments(storage, needed) {
  const total = storage?.total_bytes
  if (!total) return { used: 0, running: 0, need: 0 }
  const pct = (b) => Math.max(0, (b / total) * 100)
  const used = Math.min(100, pct(storage.used_bytes))
  const running = Math.min(100 - used, pct(storage.running_bytes || 0))
  const need = Math.min(100 - used - running, pct(needed || 0))
  return { used, running, need }
}

/** « à l'instant », « il y a 5 s », « il y a 2 min ». */
export function formatAgo(ms) {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 5) return "à l'instant"
  if (s < 60) return `il y a ${s} s`
  return `il y a ${Math.floor(s / 60)} min`
}

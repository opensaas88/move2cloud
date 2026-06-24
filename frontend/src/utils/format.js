/**
 * Utilitaires de formatage réutilisables (testables unitairement).
 */

/** Formater une taille en octets en unité lisible (o, Ko, Mo, Go, To). */
export function formatSize(bytes) {
  if (!bytes || bytes <= 0) return '0 o'
  const units = ['o', 'Ko', 'Mo', 'Go', 'To']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`
}

/** Formater une durée en secondes en texte court (ex. "2 min 5 s"). */
export function formatDuration(seconds) {
  if (!seconds || seconds < 0 || !isFinite(seconds)) return '—'
  const s = Math.round(seconds)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  if (h) return `${h} h ${m} min`
  if (m) return `${m} min ${sec} s`
  return `${sec} s`
}

/** Débit lisible (octets/seconde → Mo/s ou Go/s). */
export function formatSpeed(bytesPerSec) {
  if (!bytesPerSec || bytesPerSec <= 0) return '—'
  return `${formatSize(bytesPerSec)}/s`
}

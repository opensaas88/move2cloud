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

/** Statuts terminaux d'une tâche de migration. */
export const TERMINAL_STATUSES = ['completed', 'failed']

/** Vrai si au moins une tâche n'est pas terminée. */
export function hasActiveTask(tasks) {
  return tasks.some(t => !TERMINAL_STATUSES.includes(t.status))
}

/**
 * Ajoute aux tâches affichées celles que le serveur connaît déjà (retour sur
 * l'écran, rechargement de la page). Une tâche déjà affichée n'est ni
 * dupliquée ni remplacée : son suivi temps réel est plus récent.
 * @param {Array<{task_id: string}>} current - tâches affichées
 * @param {Array<{task_id: string}>} fetched - tâches renvoyées par l'API
 * @returns {Array}
 */
export function restoreTaskList(current, fetched) {
  const known = new Set(current.map(t => t.task_id))
  return [...current, ...(fetched || []).filter(t => !known.has(t.task_id))]
}

/**
 * Fusionne la liste des tâches affichées avec celle renvoyée par l'API.
 * Fonction pure : le calcul de `anyActive` ne dépend pas du moment où React
 * applique la mise à jour d'état (cause du gel de l'affichage en mode lot).
 * @param {Array<{task_id: string, status: string}>} current - tâches affichées
 * @param {Array<{task_id: string, status: string}>} fetched - tâches renvoyées par l'API
 * @returns {{tasks: Array, anyActive: boolean}}
 */
export function mergeTaskList(current, fetched) {
  const byId = {}
  ;(fetched || []).forEach(t => { byId[t.task_id] = t })
  const tasks = current.map(t => byId[t.task_id] || t)
  return { tasks, anyActive: hasActiveTask(tasks) }
}

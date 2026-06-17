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

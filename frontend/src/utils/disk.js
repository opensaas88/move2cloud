/**
 * Utilitaires « image disque » : formats source supportés (VMDK / QCOW2),
 * validation du nom de fichier (miroir de la validation serveur) et
 * présentation des contrôles de compatibilité.
 */

/** Extensions acceptées → format source. */
export const DISK_FORMATS = { '.vmdk': 'vmdk', '.qcow2': 'qcow2' }

/** Valeur de l'attribut `accept` d'un <input type="file">. */
export const DISK_ACCEPT = Object.keys(DISK_FORMATS).join(',')

// Même règle que le backend (schemas.validate_upload_filename).
const SAFE_NAME_RE = /^[\p{L}\p{N}_][\p{L}\p{N}_ .()+-]{0,199}$/u

/**
 * Format source déduit de l'extension, ou null si non supporté.
 * @param {string} name - nom de fichier ou clé S3
 * @returns {'vmdk'|'qcow2'|null}
 * @example diskFormatOf('srv.QCOW2') // 'qcow2'
 */
export function diskFormatOf(name) {
  const match = /\.[^./]+$/.exec(name || '')
  return match ? DISK_FORMATS[match[0].toLowerCase()] || null : null
}

/**
 * Retire l'extension disque supportée d'un nom de fichier / clé S3.
 * @example stripDiskExtension('vmdk-uploads/web01.qcow2') // 'web01'
 */
export function stripDiskExtension(name) {
  const base = (name || '').split('/').pop()
  return base.replace(/\.(vmdk|qcow2)$/i, '')
}

/**
 * Valide un fichier avant upload.
 * @param {string} name
 * @returns {string} message d'erreur, ou '' si le fichier est acceptable
 */
export function validateDiskFileName(name) {
  if (!diskFormatOf(name)) {
    return `Format non supporté : extensions acceptées ${Object.keys(DISK_FORMATS).join(', ')}.`
  }
  if (!SAFE_NAME_RE.test(name) || name.includes('..')) {
    return 'Nom de fichier invalide : utilisez lettres, chiffres, espaces et . _ - ( ) +.'
  }
  return ''
}

/** Ordre d'affichage et styles des niveaux de contrôle. */
export const CHECK_LEVELS = {
  error:   { rank: 0, label: 'Bloquant',      cls: 'text-red-600 bg-red-50 border-red-100' },
  warning: { rank: 1, label: 'Attention',     cls: 'text-amber-700 bg-amber-50 border-amber-100' },
  info:    { rank: 2, label: 'Info',          cls: 'text-accent-600 bg-accent-50 border-accent-100' },
  ok:      { rank: 3, label: 'OK',            cls: 'text-brand-600 bg-brand-50 border-brand-100' },
}

/**
 * Trie les contrôles du plus grave au moins grave et compte par niveau.
 * @param {{checks?: Array<{level: string}>}|null} report
 * @returns {{sorted: Array, counts: Record<string, number>}}
 */
export function summarizeChecks(report) {
  const checks = report?.checks || []
  const counts = { error: 0, warning: 0, info: 0, ok: 0 }
  checks.forEach(c => { counts[c.level] = (counts[c.level] || 0) + 1 })
  const sorted = [...checks].sort(
    (a, b) => (CHECK_LEVELS[a.level]?.rank ?? 9) - (CHECK_LEVELS[b.level]?.rank ?? 9))
  return { sorted, counts }
}

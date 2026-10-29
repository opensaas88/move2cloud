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

/** Libellés et styles des plateformes d'origine (cf. backend image_catalog). */
export const PLATFORMS = {
  vmware:  { label: 'VMware',  cls: 'text-sky-700 bg-sky-50 border-sky-100' },
  proxmox: { label: 'Proxmox', cls: 'text-orange-700 bg-orange-50 border-orange-100' },
  kvm:     { label: 'KVM',     cls: 'text-violet-700 bg-violet-50 border-violet-100' },
}

/**
 * Découpe un préfixe S3 en fil d'Ariane navigable.
 * @example breadcrumbs('a/b/') // [{label:'a', prefix:'a/'}, {label:'b', prefix:'a/b/'}]
 */
export function breadcrumbs(prefix) {
  const parts = (prefix || '').split('/').filter(Boolean)
  return parts.map((label, i) => ({ label, prefix: parts.slice(0, i + 1).join('/') + '/' }))
}

/** Nom affichable d'un dossier S3 (dernier segment). */
export function folderLabel(folderPrefix) {
  const parts = (folderPrefix || '').split('/').filter(Boolean)
  return parts[parts.length - 1] || folderPrefix
}

/** Identifiant unique d'une image sélectionnée (bucket + clé). */
export function selectionId(item) {
  return `${item.bucket}/${item.key}`
}

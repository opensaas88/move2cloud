/**
 * Utilitaires « image disque » : formats source supportés (VMDK, QCOW2,
 * archives OVA et sauvegardes Proxmox vzdump),
 * validation du nom de fichier (miroir de la validation serveur) et
 * présentation des contrôles de compatibilité.
 */

/** Extensions acceptées → format source (miroir de schemas.SUPPORTED_DISK_EXTENSIONS). */
export const DISK_FORMATS = {
  '.vmdk': 'vmdk',
  '.qcow2': 'qcow2',
  '.ova': 'ova',
  '.vma': 'vzdump',
  '.vma.zst': 'vzdump',
  '.vma.gz': 'vzdump',
  '.vma.lzo': 'vzdump',
}

// Extensions de la plus longue à la plus courte (`.vma.zst` avant `.vma`).
const EXTENSIONS_BY_LENGTH = Object.keys(DISK_FORMATS).sort((a, b) => b.length - a.length)

/**
 * Valeur de l'attribut `accept` d'un <input type="file"> : les navigateurs ne
 * comparent que la dernière extension (`.zst`), la validation complète est faite
 * par `validateDiskFileName`.
 */
export const DISK_ACCEPT = [...new Set(Object.keys(DISK_FORMATS).map(e => '.' + e.split('.').pop()))].join(',')

/** Libellés des formats source (fichiers disque et archives de VM). */
export const FORMAT_LABELS = {
  vmdk: 'VMDK', qcow2: 'QCOW2', ova: 'OVA', vzdump: 'vzdump', raw: 'RAW',
}

/** Vrai si le format est une archive de VM (le disque de démarrage est extrait). */
export function isArchiveFormat(format) {
  return format === 'ova' || format === 'vzdump'
}

// Même règle que le backend (schemas.validate_upload_filename).
const SAFE_NAME_RE = /^[\p{L}\p{N}_][\p{L}\p{N}_ .()+-]{0,199}$/u

/**
 * Format source déduit de l'extension, ou null si non supporté.
 * @param {string} name - nom de fichier ou clé S3
 * @returns {'vmdk'|'qcow2'|'ova'|'vzdump'|null}
 * @example diskFormatOf('vzdump-qemu-101.vma.zst') // 'vzdump'
 */
export function diskFormatOf(name) {
  const base = (name || '').split('/').pop().toLowerCase()
  const ext = EXTENSIONS_BY_LENGTH.find(e => base.endsWith(e) && base.length > e.length)
  return ext ? DISK_FORMATS[ext] : null
}

/**
 * Retire l'extension disque supportée d'un nom de fichier / clé S3.
 * @example stripDiskExtension('vmdk-uploads/web01.qcow2') // 'web01'
 */
export function stripDiskExtension(name) {
  const base = (name || '').split('/').pop()
  const ext = EXTENSIONS_BY_LENGTH.find(e => base.toLowerCase().endsWith(e))
  return ext ? base.slice(0, -ext.length) : base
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
  error:   { rank: 0, label: 'Bloquant',      cls: 'tag text-red-600 bg-red-50 border-red-100' },
  warning: { rank: 1, label: 'Attention',     cls: 'tag text-amber-700 bg-amber-50 border-amber-100' },
  info:    { rank: 2, label: 'Info',          cls: 'tag text-accent-600 bg-accent-50 border-accent-100' },
  ok:      { rank: 3, label: 'OK',            cls: 'tag tone-ok text-brand-600 bg-brand-50 border-brand-100' },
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

/**
 * Indique si virt-v2v préparera l'invité, d'après le choix et les capacités du serveur.
 * @param {'auto'|'virt-v2v'|'none'} mode
 * @param {'linux'|'windows'} osType
 * @param {{available?: boolean, windows_ready?: boolean}|null} caps - capacités virt-v2v
 * @returns {'yes'|'no'|'unavailable'} « unavailable » : demandé mais impossible sur ce serveur
 */
export function guestPreparationOutcome(mode, osType, caps) {
  if (mode === 'none' || (mode === 'auto' && osType !== 'windows')) return 'no'
  const ready = osType === 'windows' ? caps?.windows_ready : caps?.available
  if (ready) return 'yes'
  return mode === 'auto' ? 'no' : 'unavailable'
}

/** Libellés et styles des plateformes d'origine (cf. backend image_catalog). */
export const PLATFORMS = {
  vmware:  { label: 'VMware',  cls: 'tag tag-plain text-sky-700 bg-sky-50 border-sky-100' },
  proxmox: { label: 'Proxmox', cls: 'tag tag-plain text-orange-700 bg-orange-50 border-orange-100' },
  kvm:     { label: 'KVM',     cls: 'tag tag-plain text-violet-700 bg-violet-50 border-violet-100' },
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

/**
 * Ce qui manque au serveur pour préparer un Windows, sous les noms connus de l'administrateur.
 * @param {{available?: boolean, virtio_win?: string|null, firstboot_tool?: boolean}|null} caps - capacités virt-v2v
 * @returns {string[]} vide si tout est présent
 * @example missingWindowsTools({ available: true, virtio_win: null, firstboot_tool: true }) // ['virtio-win']
 */
export function missingWindowsTools(caps) {
  return [
    !caps?.available && 'virt-v2v',
    !caps?.virtio_win && 'virtio-win',
    !caps?.firstboot_tool && 'rhsrvany.exe',
  ].filter(Boolean)
}

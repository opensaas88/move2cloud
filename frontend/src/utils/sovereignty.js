/**
 * Souveraineté des données — localisation des régions OVHcloud.
 * Sert au bandeau de réassurance (résidence des données).
 */

const REGIONS = {
  gra: { city: 'Gravelines', country: 'France', flag: '🇫🇷' },
  sbg: { city: 'Strasbourg', country: 'France', flag: '🇫🇷' },
  rbx: { city: 'Roubaix', country: 'France', flag: '🇫🇷' },
}

const STORAGE_KEY = 'cmt.config.v1'

/** Résout la localisation d'une région OVH (code type "gra"). */
export function regionLocation(code) {
  const key = (code || '').toLowerCase().slice(0, 3)
  return REGIONS[key] || { city: null, country: 'Union européenne', flag: '🇪🇺' }
}

/** Lit la région S3 configurée (persistée par l'écran Configuration). */
export function getConfiguredRegion() {
  try {
    const cfg = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}
    return cfg.s3?.region || 'gra'
  } catch {
    return 'gra'
  }
}

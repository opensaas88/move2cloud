/**
 * Souveraineté des données — régions OVHcloud et leur localisation.
 * Sert à la configuration S3, au bandeau de réassurance et à la carte de l'accueil.
 */

/** Régions Object Storage proposées. Une nouvelle région se place aussi sur la carte
 *  (`style/FranceMap.jsx`) et se déclare côté serveur (`s3_service`, `report_service`). */
export const OVH_S3_REGIONS = {
  gra: { label: 'Gravelines (GRA)', endpoint: 'https://s3.gra.io.cloud.ovh.net' },
  sbg: { label: 'Strasbourg (SBG)', endpoint: 'https://s3.sbg.io.cloud.ovh.net' },
  rbx: { label: 'Roubaix (RBX)', endpoint: 'https://s3.rbx.io.cloud.ovh.net' },
  'eu-west-par': { label: 'Paris (EU-WEST-PAR)', endpoint: 'https://s3.eu-west-par.io.cloud.ovh.net' },
}

const REGIONS = {
  gra: { city: 'Gravelines', country: 'France', flag: '🇫🇷' },
  sbg: { city: 'Strasbourg', country: 'France', flag: '🇫🇷' },
  rbx: { city: 'Roubaix', country: 'France', flag: '🇫🇷' },
  'eu-west-par': { city: 'Paris', country: 'France', flag: '🇫🇷' },
}

const STORAGE_KEY = 'cmt.config.v1'

/** Résout la localisation d'une région OVH (code type "gra", "GRA11" ou "eu-west-par"). */
export function regionLocation(code) {
  const key = (code || '').toLowerCase()
  return REGIONS[key] || REGIONS[key.slice(0, 3)] || { city: null, country: 'Union européenne', flag: '🇪🇺' }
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

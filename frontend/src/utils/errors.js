/**
 * Messages d'erreur lisibles à partir des échecs d'appels API (axios).
 */

/** Préfixe ajouté par Pydantic aux messages des validateurs du backend. */
const PYDANTIC_PREFIX = /^Value error,\s*/

/**
 * Extrait un message affichable d'une erreur axios. FastAPI renvoie `detail`
 * sous forme de texte (HTTPException) ou de liste d'objets (validation, 422) :
 * cette liste ne doit jamais être passée telle quelle à React.
 *
 * @param {any} err - erreur levée par axios
 * @returns {string}
 * @example apiErrorMessage({ response: { data: { detail: 'Refusé' } } }) // 'Refusé'
 */
export function apiErrorMessage(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map(d => String(d?.msg || '').replace(PYDANTIC_PREFIX, ''))
      .filter(Boolean)
    if (messages.length) return messages.join(' ')
  }
  if (err?.code === 'ERR_NETWORK') return 'Serveur injoignable. Vérifiez votre connexion, puis réessayez.'
  return err?.message || 'Erreur inconnue'
}

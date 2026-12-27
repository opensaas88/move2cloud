import { describe, it, expect } from 'vitest'
import { apiErrorMessage } from './errors'

const http = (detail) => ({ message: 'Request failed', response: { data: { detail } } })

describe('apiErrorMessage', () => {
  it('rend le texte renvoyé par le serveur', () => {
    expect(apiErrorMessage(http('Refusé'))).toBe('Refusé')
  })

  it('met à plat une liste de validation 422, sans préfixe Pydantic', () => {
    expect(apiErrorMessage(http([{ msg: 'Value error, Extension refusée.' }, { msg: 'Trop long' }])))
      .toBe('Extension refusée. Trop long')
  })

  it('explique une coupure réseau et garde un repli', () => {
    expect(apiErrorMessage({ code: 'ERR_NETWORK', message: 'Network Error' })).toContain('Serveur injoignable')
    expect(apiErrorMessage(http([]))).toBe('Request failed')
    expect(apiErrorMessage(undefined)).toBe('Erreur inconnue')
  })
})

/**
 * Écran de connexion (SSO GitHub seul) : rendu côté serveur, sans DOM.
 *
 * Vérifie ce que la mise en page « Console PRA » ne doit pas changer : la
 * même adresse de départ OAuth, aucun champ de saisie, et l'erreur reçue en
 * propriété affichée dans un encadré `role="alert"`.
 */
import { describe, it, expect } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import Login from './Login'
import { githubLoginUrl } from '../api/client'

describe('Login', () => {
  it('envoie vers le même flux OAuth GitHub, sans champ', () => {
    const html = renderToStaticMarkup(<Login />)
    expect(html).toContain(`href="${githubLoginUrl()}"`)
    expect(githubLoginUrl()).toBe('/api/auth/github/login')
    expect(html).toContain('Continuer avec GitHub')
    expect(html).not.toContain('<input')
    expect(html).not.toContain('role="alert"')
    expect(html).toContain('aria-busy="false"')
  })

  it("affiche l'erreur dans un encadré d'alerte", () => {
    const html = renderToStaticMarkup(<Login error="Compte 'octocat' non autorisé." />)
    expect(html).toMatch(/role="alert"[^>]*>.*Compte &#x27;octocat&#x27; non autorisé\./s)
  })
})

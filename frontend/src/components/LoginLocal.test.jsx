// @vitest-environment jsdom
/**
 * Connexion par identifiant / mot de passe : quel écran selon la
 * configuration du serveur, quelle erreur après un échec, et le même
 * parcours qu'avec GitHub après un succès (App rendue avec l'API simulée).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'

const api = vi.hoisted(() => ({
  loginLocal: vi.fn(),
  getAuthConfig: vi.fn(),
  getCurrentUser: vi.fn(),
}))

vi.mock('../api/client', async (importOriginal) => {
  const real = await importOriginal()
  return {
    ...real,
    loginLocal: api.loginLocal,
    getAuthConfig: api.getAuthConfig,
    getCurrentUser: api.getCurrentUser,
    logout: vi.fn(() => Promise.resolve({})),
    getConfigStatus: vi.fn(() => Promise.resolve({ data: { configured: false } })),
    listProfiles: vi.fn(() => Promise.resolve({ data: [] })),
    getNotificationStatus: vi.fn(() => Promise.resolve({ data: {} })),
    getSystemStorage: vi.fn(() => Promise.reject(new Error('hors sujet'))),
  }
})

import Login from './Login'
import App from '../App'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

let container
let root

async function render(ui) {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => { root.render(ui) })
  await flush()
}

async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
  }
}

/** Saisie dans un champ contrôlé React (passe par le setter natif). */
function type(input, value) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

async function submit(username, password) {
  await act(async () => {
    type(container.querySelector('#cm-login-username'), username)
    type(container.querySelector('#cm-login-password'), password)
  })
  await act(async () => {
    container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  })
  await flush()
}

const githubLink = () => container.querySelector('a[href="/api/auth/github/login"]')
const submitButton = () =>
  [...container.querySelectorAll('button')].find(b => b.textContent.trim() === 'Se connecter')

beforeEach(() => {
  api.loginLocal.mockReset()
  api.getAuthConfig.mockReset()
  api.getCurrentUser.mockReset()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
})

describe('Login — selon la configuration', () => {
  it('GitHub et comptes locaux : bouton, séparateur « ou », formulaire', async () => {
    await render(<Login githubEnabled localEnabled />)
    expect(githubLink()).not.toBeNull()
    expect(container.querySelector('.cm-login-or')?.textContent).toBe('ou')
    const user = container.querySelector('#cm-login-username')
    const pass = container.querySelector('#cm-login-password')
    expect(user.getAttribute('autocomplete')).toBe('username')
    expect(pass.getAttribute('autocomplete')).toBe('current-password')
    expect(pass.getAttribute('type')).toBe('password')
    expect(container.querySelector('label[for="cm-login-username"]').textContent).toBe('Identifiant')
    expect(container.querySelector('label[for="cm-login-password"]').textContent).toBe('Mot de passe')
    expect(submitButton().className).toContain('cm-login-btn-secondary')
    expect(container.textContent).toContain('Après 5 échecs, nouvel essai possible dans 15 minutes.')
  })

  it('comptes locaux seuls : le formulaire seul, sans GitHub', async () => {
    await render(<Login githubEnabled={false} localEnabled />)
    expect(githubLink()).toBeNull()
    expect(container.querySelector('.cm-login-or')).toBeNull()
    expect(container.querySelector('#cm-login-username')).not.toBeNull()
    expect(submitButton().className).toContain('cm-login-btn-primary')
  })

  it('aucune méthode annoncée : écran GitHub d’avant, sans champ', async () => {
    await render(<Login githubEnabled={false} localEnabled={false} />)
    expect(githubLink()).not.toBeNull()
    expect(container.querySelector('input')).toBeNull()
  })
})

describe('Login — soumission', () => {
  it('affiche le message du serveur en role="alert" après un 401', async () => {
    api.loginLocal.mockRejectedValue({
      response: { status: 401, data: { detail: 'Identifiant ou mot de passe incorrect.' } },
    })
    const onLoggedIn = vi.fn()
    await render(<Login githubEnabled localEnabled onLoggedIn={onLoggedIn} />)
    await submit('operateur1', 'mauvais')
    expect(api.loginLocal).toHaveBeenCalledWith('operateur1', 'mauvais')
    const alert = container.querySelector('[role="alert"]')
    expect(alert?.textContent).toContain('Identifiant ou mot de passe incorrect.')
    expect(container.querySelector('#cm-login-password').value).toBe('')
    expect(container.querySelector('#cm-login-password').getAttribute('aria-invalid')).toBe('true')
    expect(onLoggedIn).not.toHaveBeenCalled()
  })

  it('affiche le blocage 429 du serveur', async () => {
    api.loginLocal.mockRejectedValue({
      response: { status: 429, data: { detail: 'Trop de tentatives de connexion échouées. Réessayez dans 15 minutes.' } },
    })
    await render(<Login githubEnabled={false} localEnabled />)
    await submit('operateur1', 'mauvais')
    expect(container.querySelector('[role="alert"]').textContent).toContain('Réessayez dans 15 minutes.')
  })

  it('champs vides : pas d’appel, message d’aide', async () => {
    await render(<Login githubEnabled={false} localEnabled />)
    await submit('', '')
    expect(api.loginLocal).not.toHaveBeenCalled()
    expect(container.querySelector('[role="alert"]').textContent).toContain('Saisissez votre identifiant')
  })
})

describe('App — parcours après connexion locale', () => {
  it('local seul : formulaire, puis l’application avec l’utilisateur', async () => {
    api.getAuthConfig.mockResolvedValue({ data: { github_enabled: false, login_url: null, local_enabled: true } })
    api.getCurrentUser.mockRejectedValue({ response: { status: 401 } })
    const user = { login: 'operateur1', name: 'operateur1', avatar_url: null, provider: 'local' }
    api.loginLocal.mockResolvedValue({ data: user })

    await render(<App />)
    expect(githubLink()).toBeNull()
    expect(container.querySelector('#cm-login-username')).not.toBeNull()

    await submit('operateur1', 'correct-horse-battery')
    expect(container.querySelector('#cm-login-username')).toBeNull()
    expect(container.querySelector('header')?.textContent).toContain('operateur1')
    expect(container.querySelector('[aria-label="Se déconnecter"]')).not.toBeNull()
  })

  it('aucune méthode : pas d’écran de connexion (comportement d’avant)', async () => {
    api.getAuthConfig.mockResolvedValue({ data: { github_enabled: false, login_url: null, local_enabled: false } })
    await render(<App />)
    expect(container.querySelector('.cm-login')).toBeNull()
    expect(api.getCurrentUser).not.toHaveBeenCalled()
  })
})

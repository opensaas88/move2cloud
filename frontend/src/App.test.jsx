// @vitest-environment jsdom
/**
 * Parcours de l'opérateur dans App (API simulée) : retour sur la
 * configuration, changement de profil, tâches retrouvées au retour sur
 * « Conversion » et refus du serveur affichés.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'

const ok = (data) => Promise.resolve({ data })
const server = vi.hoisted(() => ({ configured: true, profile: 'default', tasks: [] }))

vi.mock('./api/client', () => ({
  getAuthConfig: vi.fn(() => ok({ github_enabled: false, local_enabled: false })),
  getCurrentUser: vi.fn(),
  logout: vi.fn(),
  getSystemStorage: vi.fn(() => ok(null)),
  getConfigStatus: vi.fn(() => ok({
    s3_configured: server.configured, ovh_configured: server.configured,
    s3_bucket: server.configured ? `bucket-${server.profile}` : null,
    s3_region: null, s3_endpoint: null, ovh_region: null, ovh_project_id: null,
  })),
  saveS3Credentials: vi.fn(() => ok({})),
  saveOVHCredentials: vi.fn(() => ok({})),
  testS3Connection: vi.fn(() => ok({})),
  testOVHConnection: vi.fn(() => ok({})),
  disconnectCredentials: vi.fn(() => ok({})),
  listProfiles: vi.fn(() => ok(['default', 'client-b'].map(name => ({
    name, active: name === server.profile, s3_configured: true, ovh_configured: true,
  })))),
  createProfile: vi.fn(),
  selectProfile: vi.fn((name) => { server.profile = name; return ok({}) }),
  deleteProfile: vi.fn(),
  getNotificationStatus: vi.fn(() => ok({})),
  saveNotifications: vi.fn(),
  testNotification: vi.fn(),
  startConversion: vi.fn(),
  getTaskStatus: vi.fn(() => ok({})),
  taskEventsUrl: (id) => `/events/${id}`,
  taskReportUrl: (id) => `/report/${id}`,
  listS3Objects: vi.fn(() => ok({
    objects: [{ key: 'vmdk-uploads/a.vmdk', size: 1 }, { key: 'vmdk-uploads/b.vmdk', size: 1 }],
  })),
  listFlavors: vi.fn(() => ok([])),
  listTasks: vi.fn(() => ok(server.tasks)),
  getCapabilities: vi.fn(() => ok({ virt_v2v: null })),
  listBuckets: vi.fn(() => ok({ buckets: [] })),
  browseBucket: vi.fn(),
  preflightImage: vi.fn(),
}))

import App from './App'
import { listTasks, startConversion } from './api/client'
import { setStyle } from './style/style'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

let container
let root

/** Laisse les promesses de l'API simulée se résoudre. */
async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
  }
}

const steps = () => [...container.querySelectorAll('nav[aria-label="Étapes"] button')]
const currentStep = () => steps().findIndex(b => b.getAttribute('aria-current') === 'step')
const field = (name) => container.querySelector(`input[name="${name}"]`)
const buttons = (text) => [...container.querySelectorAll('button')].filter(b => b.textContent.includes(text))

async function click(el) {
  await act(async () => { el.click() })
  await flush()
}

async function type(el, value) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, value)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function fillS3() {
  await type(field('access_key'), 'cle-du-client-a')
  await type(field('secret_key'), 'secret-du-client-a')
}

beforeEach(async () => {
  Object.assign(server, { configured: true, profile: 'default', tasks: [] })
  localStorage.clear()
  vi.clearAllMocks()
  vi.spyOn(console, 'error').mockImplementation(() => {})
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => { root.render(<App />) })
  await flush()
})

afterEach(async () => {
  await act(async () => { root.unmount() })
  container.remove()
  delete document.documentElement.dataset.style
  vi.restoreAllMocks()
})

describe('étape Configuration', () => {
  it('reste ouverte quand on y revient avec des accès déjà enregistrés', async () => {
    await click(steps()[1])
    expect(currentStep()).toBe(1)
    await click(steps()[0])
    expect(currentStep()).toBe(0)
  })

  it("passe à l'upload après une validation par l'opérateur", async () => {
    await fillS3()
    await type(field('bucket_name'), 'mon-bucket')
    await click(buttons('Sauvegarder & Tester')[0])
    expect(currentStep()).toBe(1)
  })

  it("vide les accès de l'ancien client au changement de profil, sans changer d'étape", async () => {
    await fillS3()
    await click(buttons('client-b')[0])
    expect(currentStep()).toBe(0)
    expect(field('access_key').value).toBe('')
    expect(field('secret_key').value).toBe('')
    expect(field('bucket_name').value).toBe('bucket-client-b')
  })
})

describe('étape Conversion', () => {
  it('retrouve les tâches du serveur en revenant sur l’écran', async () => {
    server.tasks = [{ task_id: 't1', image_name: 'web01', status: 'converting', progress: 40 }]
    await click(steps()[2])
    expect(container.textContent).toContain('#t1')
    await click(steps()[1])
    await click(steps()[2])
    expect(container.textContent).toContain('#t1')
    expect(listTasks).toHaveBeenCalledTimes(2)
  })

  it('affiche le refus du serveur', async () => {
    startConversion.mockRejectedValueOnce({ response: { data: { detail: 'Préparation virt-v2v impossible' } } })
    await click(steps()[2])
    await click(buttons('a.vmdk')[0])
    await type(container.querySelector('input[placeholder="mon-image-migrated"]'), 'web01')
    await click(buttons('Convertir & Importer vers OVH')[0])
    const alert = container.querySelector('[role="alert"]')
    expect(alert.textContent).toContain('Migration non lancée')
    expect(alert.textContent).toContain('Préparation virt-v2v impossible')
  })

  it('garde sélectionnées les seules images refusées du lot', async () => {
    startConversion
      .mockResolvedValueOnce({ data: { task_id: 't1', status: 'completed', progress: 100 } })
      .mockRejectedValueOnce({ response: { data: { detail: [{ msg: 'Value error, Nom refusé.' }] } } })
    await click(steps()[2])
    await click(buttons('Migration par lot')[0])
    await click(buttons('Tout sélectionner')[0])
    await click(buttons('Lancer 2 migrations')[0])
    expect(container.querySelector('[role="alert"]').textContent).toContain('b.vmdk : Nom refusé.')
    const boxes = [...container.querySelectorAll('input[type="checkbox"]')]
    expect(boxes.map(b => b.checked)).toEqual([false, true])
  })
})

describe('bascule de style', () => {
  const navs = () => container.querySelectorAll('nav[aria-label="Étapes"]')
  const toggle = () => click(container.querySelector('[data-style-toggle]'))

  it("garde l'étape et la saisie en cours, avec une seule navigation", async () => {
    await act(async () => { setStyle('classique') })
    await fillS3()
    for (const inHeader of [true, false]) {
      await toggle()
      expect(document.documentElement.dataset.style).toBe(inHeader ? 'lumiere' : 'classique')
      expect(navs()).toHaveLength(1)
      expect(!!navs()[0].closest('header')).toBe(inHeader)
      expect(currentStep()).toBe(0)
      expect(field('access_key').value).toBe('cle-du-client-a')
      expect(field('secret_key').value).toBe('secret-du-client-a')
    }
    await click(steps()[2])
    const imageName = () => container.querySelector('input[placeholder="mon-image-migrated"]')
    await click(buttons('a.vmdk')[0])
    await type(imageName(), 'web01')
    for (let i = 0; i < 2; i++) {
      await toggle()
      expect(navs()).toHaveLength(1)
      expect(currentStep()).toBe(2)
      expect(imageName().value).toBe('web01')
    }
  })
})

describe("carte de l'accueil", () => {
  const selected = () => [...container.querySelectorAll('.map-site.is-selected')].map(g => g.textContent)

  it('met en avant la région enregistrée', async () => {
    localStorage.setItem('cmt.config.v1', JSON.stringify({ s3: { region: 'sbg' } }))
    await act(async () => { root.render(<App key="sbg" />) })
    await flush()
    expect(selected()).toEqual(['Strasbourg'])
  })

  it('suit la région choisie, comme le bandeau de souveraineté et l’adresse S3', async () => {
    await act(async () => { root.render(<App key="par" />) })
    await flush()
    const select = container.querySelector('select[name="region"]')
    await act(async () => {
      select.value = 'eu-west-par'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(selected()).toEqual(['Paris'])
    expect(container.querySelector('.sov-text').textContent).toContain('Paris (France)')
    expect(JSON.parse(localStorage.getItem('cmt.config.v1')).s3.endpoint_url)
      .toBe('https://s3.eu-west-par.io.cloud.ovh.net')
  })

  it('ne désigne aucun site pour une région hors de la carte', async () => {
    localStorage.setItem('cmt.config.v1', JSON.stringify({ s3: { region: 'waw' } }))
    await act(async () => { root.render(<App key="waw" />) })
    await flush()
    expect(selected()).toEqual([])
    expect(container.querySelector('.map-flow')).toBeNull()
  })
})

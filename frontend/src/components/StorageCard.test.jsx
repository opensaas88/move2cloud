// @vitest-environment jsdom
/**
 * Carte « Disque de conversion » rendue dans TaskMonitor (API simulée) et
 * pastille « Disque : N Go libres » de l'en-tête.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'

const GIB = 1024 ** 3
const disk = vi.hoisted(() => ({ available: 186, low: false, fail: false, calls: [], caps: null }))

vi.mock('../api/client', () => ({
  startConversion: vi.fn(() => Promise.resolve({ data: { task_id: 't1', status: 'pending' } })),
  getTaskStatus: vi.fn(() => Promise.resolve({ data: {} })),
  taskEventsUrl: (id) => `/api/conversion/tasks/${id}/events`,
  taskReportUrl: (id) => `/api/conversion/tasks/${id}/report`,
  listS3Objects: vi.fn(() => Promise.resolve({
    data: { objects: [{ key: 'vmdk-uploads/srv-erp01.vmdk', size: 42 * 1024 ** 3 }] },
  })),
  listFlavors: vi.fn(() => Promise.resolve({ data: [] })),
  listTasks: vi.fn(() => Promise.resolve({ data: [] })),
  getCapabilities: vi.fn(() => (disk.caps ? Promise.resolve({ data: { virt_v2v: disk.caps } }) : Promise.reject(new Error('503')))),
  listBuckets: vi.fn(() => Promise.resolve({ data: [] })),
  browseBucket: vi.fn(() => Promise.resolve({ data: { folders: [], images: [] } })),
  preflightImage: vi.fn(() => Promise.resolve({ data: {} })),
  getAuthConfig: vi.fn(() => Promise.resolve({ data: { github_enabled: false, local_enabled: false } })),
  getCurrentUser: vi.fn(() => Promise.reject(new Error('401'))),
  logout: vi.fn(() => Promise.resolve({})),
  getConfigStatus: vi.fn(() => Promise.resolve({ data: { configured: false } })),
  listProfiles: vi.fn(() => Promise.resolve({ data: [] })),
  getNotificationStatus: vi.fn(() => Promise.resolve({ data: {} })),
  getSystemStorage: vi.fn((sources = []) => {
    disk.calls.push(sources)
    if (disk.fail) return Promise.reject(new Error('503'))
    const G = 1024 ** 3
    const size = sources.reduce((t, s) => t + s.size, 0)
    return Promise.resolve({
      data: {
        path: '/data/tmp', total_bytes: 500 * G, used_bytes: 270 * G, free_bytes: 230 * G,
        running_bytes: 44 * G, running_tasks: 1, running_unestimated: 0,
        available_bytes: disk.available * G, factor: 2.5, low: disk.low,
        needed_bytes: sources.length ? Math.round(size * 2.5) : null,
        sources_estimated: sources.length,
      },
    })
  }),
}))

import TaskMonitor from './TaskMonitor'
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
  for (let i = 0; i < 6; i++) {
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
  }
}

async function click(el) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
  await flush()
}

function type(input, value) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

const card = () => container.querySelector('[data-testid="storage-card"]')
const verdict = () => card().querySelector('[data-verdict]')
const buttonByText = (text) => [...container.querySelectorAll('button')].find(b => b.textContent.includes(text))
const convertButton = () => buttonByText('Convertir & Importer vers OVH')

async function chooseErp() {
  await click(buttonByText('srv-erp01.vmdk'))
  const name = container.querySelector('input[placeholder="mon-image-migrated"]')
  await act(async () => { type(name, 'srv-erp01-migrated') })
  await flush()
}

beforeEach(() => {
  disk.available = 186
  disk.low = false
  disk.fail = false
  disk.calls = []
  disk.caps = null
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
})

describe('Carte « Disque de conversion »', () => {
  it('assez d’espace : chiffres, lignes, verdict OK, bouton actif', async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    await chooseErp()
    expect(disk.calls.at(-1)).toEqual([{ name: 'vmdk-uploads/srv-erp01.vmdk', size: 42 * GIB }])
    const text = card().textContent
    expect(text).toContain('186\u00a0Go')
    expect(text).toContain('libres sur 500\u00a0Go')
    expect(text).toContain('srv-erp01.vmdk · 42\u00a0Go')
    expect(text).toContain('Besoin estimé (source + QCOW2, × 2,5)105\u00a0Go')
    expect(text).toContain('Libre après cette migration81\u00a0Go')
    expect(verdict().dataset.verdict).toBe('ok')
    expect(verdict().textContent).toContain("Assez d'espace pour lancer cette conversion.")
    expect(convertButton().disabled).toBe(false)
    expect(container.querySelector('#disk-block-reason')).toBeNull()
  })

  it('espace insuffisant : verdict, bouton Convertir désactivé et expliqué', async () => {
    disk.available = 64
    await render(<TaskMonitor uploadedFile={null} />)
    await chooseErp()
    expect(verdict().dataset.verdict).toBe('insufficient')
    expect(verdict().textContent).toContain('105\u00a0Go nécessaires, 64\u00a0Go libres')
    expect(verdict().textContent).toContain('/data/tmp')
    const btn = convertButton()
    expect(btn.disabled).toBe(true)
    expect(btn.getAttribute('aria-describedby')).toBe('disk-block-reason')
    expect(container.querySelector('#disk-block-reason').textContent).toContain('espace disque insuffisant')
  })

  it('espace insuffisant en mode lot : bouton de lancement désactivé', async () => {
    disk.available = 64
    await render(<TaskMonitor uploadedFile={null} />)
    await click(buttonByText('Migration par lot'))
    const box = container.querySelector('input[type="checkbox"]')
    await click(box)
    expect(buttonByText('Lancer 1 migration').disabled).toBe(true)
  })

  it('taille inconnue : texte neutre à la place du verdict, bouton non bloqué', async () => {
    disk.available = 1
    await render(<TaskMonitor uploadedFile={null} />)
    const input = container.querySelector('input[placeholder^="vmdk-uploads/mon-image"]')
    await act(async () => { type(input, 'ailleurs/inconnu.vmdk') })
    await flush()
    expect(verdict().dataset.verdict).toBe('unknown')
    expect(verdict().textContent).toContain('Taille de la source inconnue')
    expect(card().textContent).toContain('inconnu.vmdk · taille inconnue')
    // Pas de taille → la volumétrie est demandée sans source.
    expect(disk.calls.at(-1)).toEqual([])
    expect(convertButton().getAttribute('aria-describedby')).toBeNull()
    expect(container.querySelector('#disk-block-reason')).toBeNull()
  })

  it('volumétrie indisponible : rien n’est bloqué', async () => {
    disk.fail = true
    await render(<TaskMonitor uploadedFile={null} />)
    await chooseErp()
    expect(verdict().dataset.verdict).toBe('error')
    expect(card().textContent).toContain('Volumétrie indisponible')
    expect(container.querySelector('#disk-block-reason')).toBeNull()
  })

  it('Actualiser relance la lecture', async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    const before = disk.calls.length
    await click(buttonByText('Actualiser'))
    expect(disk.calls.length).toBe(before + 1)
  })
})

describe('Pastille de l’en-tête', () => {
  it('affiche l’espace libre, verte sans alerte', async () => {
    await render(<App />)
    const pill = container.querySelector('[data-testid="disk-pill"]')
    expect(pill.textContent).toBe('Disque :\u00a0186\u00a0Go\u00a0libres')
    expect(pill.dataset.low).toBe('false')
    expect(pill.className).toContain('bg-brand-50')
  })

  it('orange quand le serveur signale low', async () => {
    disk.low = true
    disk.available = 18
    await render(<App />)
    const pill = container.querySelector('[data-testid="disk-pill"]')
    expect(pill.dataset.low).toBe('true')
    expect(pill.className).toContain('bg-amber-50')
    expect(pill.textContent).toContain('18\u00a0Go')
  })

  it('se rafraîchit au retour sur l’onglet du navigateur', async () => {
    await render(<App />)
    const before = disk.calls.length
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
    await flush()
    expect(disk.calls.length).toBe(before + 1)
  })
})

describe('Pilotes pour VM Windows', () => {
  const READY = { available: true, windows_ready: true, virtio_win: '/usr/share/virtio-win/virtio-win.iso', firstboot_tool: true, kvm: true }
  const tools = () => card().querySelector('[data-windows]')

  it('installés : affiché sans choisir de VM Windows', async () => {
    disk.caps = READY
    await render(<TaskMonitor uploadedFile={null} />)
    expect(tools().dataset.windows).toBe('ready')
    expect(tools().textContent).toContain('installés')
    expect(tools().textContent).not.toContain('KVM')
  })

  it('absents : nomme ce qui manque, puis « Actualiser » relit l\'état', async () => {
    disk.caps = { ...READY, windows_ready: false, virtio_win: null }
    await render(<TaskMonitor uploadedFile={null} />)
    expect(tools().dataset.windows).toBe('missing')
    expect(tools().textContent).toContain('Il manque virtio-win :')
    expect(tools().textContent).toContain('fetch-v2v-tools.sh')
    disk.caps = READY
    await click(buttonByText('Actualiser'))
    expect(tools().dataset.windows).toBe('ready')
  })

  it('serveur injoignable : état inconnu, sans accuser les pilotes', async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    expect(tools().dataset.windows).toBe('unknown')
    expect(tools().textContent).not.toContain('absents')
  })
})

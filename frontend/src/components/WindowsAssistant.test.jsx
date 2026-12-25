// @vitest-environment jsdom
/**
 * Fiche et assistant « VM Windows » de l'écran Conversion.
 *
 * Rendu réel de TaskMonitor dans jsdom (API simulée) : la fiche n'apparaît
 * que pour Windows, « Appliquer » règle bien le formulaire, les cases sont
 * gardées par image dans localStorage, Échap ferme la modale et rend le
 * focus au bouton qui l'a ouverte.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'

const caps = {
  available: true, version: '2.5.6', virtio_win: '/usr/share/virtio-win/virtio-win.iso',
  firstboot_tool: true, kvm: true, windows_ready: true, linux_ready: true,
}
let currentCaps = caps

vi.mock('../api/client', () => ({
  startConversion: vi.fn(() => Promise.resolve({ data: {} })),
  getTaskStatus: vi.fn(() => Promise.resolve({ data: {} })),
  taskEventsUrl: (id) => `/api/conversion/tasks/${id}/events`,
  taskReportUrl: (id) => `/api/conversion/tasks/${id}/report`,
  listS3Objects: vi.fn(() => Promise.resolve({ data: { objects: [{ key: 'vmdk-uploads/srv-erp01.vmdk', size: 1 }] } })),
  listFlavors: vi.fn(() => Promise.resolve({ data: [] })),
  listTasks: vi.fn(() => Promise.resolve({ data: [] })),
  getCapabilities: vi.fn(() => Promise.resolve({ data: { virt_v2v: currentCaps } })),
  listBuckets: vi.fn(() => Promise.resolve({ data: [] })),
  browseBucket: vi.fn(() => Promise.resolve({ data: { folders: [], images: [] } })),
  preflightImage: vi.fn(() => Promise.resolve({ data: {} })),
  getSystemStorage: vi.fn(() => Promise.resolve({ data: null })),
}))

import TaskMonitor from './TaskMonitor'
import { recommendedSettings, storageKey, loadChecked, CHECKLIST_IDS } from '../utils/windowsChecklist'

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

/** Laisse les promesses (API simulée, React.lazy) se résoudre. */
async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
  }
}

/** Sélecteur du formulaire repéré par le libellé qui le précède. */
function selectByLabel(label) {
  const lab = [...container.querySelectorAll('label')].find(l => l.textContent.trim() === label)
  return lab?.parentElement.querySelector('select')
}

async function choose(select, value) {
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set
  await act(async () => {
    setter.call(select, value)
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
}

async function click(el) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
  await flush()
}

/** Ouvre l'assistant et attend le chargement du module (React.lazy). */
async function openAssistant() {
  await click(button("Ouvrir l'assistant Windows"))
  for (let i = 0; i < 100 && !dialog(); i++) {
    await act(async () => { await new Promise(r => setTimeout(r, 10)) })
  }
}

const button = (text) => [...document.querySelectorAll('button')].find(b => b.textContent.includes(text))
const sheet = () => container.querySelector('[aria-label="Fiche Windows"]')
const dialog = () => document.querySelector('[role="dialog"]')

beforeEach(() => {
  currentCaps = caps
  window.localStorage.clear()
})

afterEach(async () => {
  await act(async () => { root.unmount() })
  container.remove()
})

describe('Fiche Windows', () => {
  it("n'apparaît que lorsque le type d'OS vaut Windows, en unitaire comme en lot", async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    expect(sheet()).toBeNull()

    await choose(selectByLabel("Type d'OS"), 'windows')
    expect(sheet()).not.toBeNull()
    expect(sheet().textContent).toContain('Checklist : 0 / 11')
    expect(sheet().textContent).toContain('Pilotes VirtIO (virt-v2v)')

    await choose(selectByLabel("Type d'OS"), 'linux')
    expect(sheet()).toBeNull()

    await click(button('Migration par lot'))
    expect(sheet()).toBeNull()
    await choose(selectByLabel("Type d'OS"), 'windows')
    expect(sheet()).not.toBeNull()
  })
})

describe('Assistant Windows', () => {
  it('« Appliquer les réglages recommandés » règle bus, préparation et firmware', async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    await choose(selectByLabel("Type d'OS"), 'windows')
    await choose(selectByLabel('Bus disque'), 'virtio')
    await choose(selectByLabel('Firmware de démarrage'), 'bios')
    await choose(selectByLabel("Préparation de l'invité"), 'none')

    await openAssistant()
    expect(dialog()).not.toBeNull()
    await click([...dialog().querySelectorAll('[role="tab"]')][1])
    await click(button('Appliquer les réglages recommandés'))
    await click(dialog().querySelector('button[aria-label="Fermer"]'))

    expect(dialog()).toBeNull()
    expect(selectByLabel('Bus disque').value).toBe('scsi')
    expect(selectByLabel('Firmware de démarrage').value).toBe('auto')
    expect(selectByLabel("Préparation de l'invité").value).toBe('auto')
  })

  it('recommande IDE quand virt-v2v ne peut pas préparer Windows', () => {
    expect(recommendedSettings(caps)).toEqual({ diskBus: 'scsi', guestPreparation: 'auto', firmware: 'auto' })
    expect(recommendedSettings({ ...caps, firstboot_tool: false, windows_ready: false }).diskBus).toBe('ide')
    expect(recommendedSettings(null).diskBus).toBe('ide')
  })

  it('garde les cases cochées par image dans localStorage', async () => {
    await render(<TaskMonitor uploadedFile={{ s3Key: 'vmdk-uploads/srv-erp01.vmdk', fileName: 'srv-erp01.vmdk' }} />)
    await choose(selectByLabel("Type d'OS"), 'windows')
    await openAssistant()
    const box = dialog().querySelector('input[type="checkbox"]')
    await click(box)
    // Nouvelle lecture du DOM : un rendu qui aurait planté laisserait
    // l'ancienne case, cochée par le clic natif, détachée du document.
    expect(dialog().querySelector('input[type="checkbox"]').checked).toBe(true)
    expect(JSON.parse(window.localStorage.getItem(storageKey('vmdk-uploads/srv-erp01.vmdk')))).toEqual([CHECKLIST_IDS[0]])
    expect(sheet().textContent).toContain('Checklist : 1 / 11')

    // Démontage puis nouveau rendu : la progression est relue.
    await act(async () => { root.unmount() })
    container.remove()
    await render(<TaskMonitor uploadedFile={{ s3Key: 'vmdk-uploads/srv-erp01.vmdk', fileName: 'srv-erp01.vmdk' }} />)
    await choose(selectByLabel("Type d'OS"), 'windows')
    expect(sheet().textContent).toContain('Checklist : 1 / 11')

    // Une autre image a sa propre progression.
    expect(loadChecked('vmdk-uploads/autre.vmdk')).toEqual([])
  })

  it('survit à un localStorage indisponible', async () => {
    const spy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('SecurityError') })
    const spy2 = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('QuotaExceededError') })
    // Une exception levée dans un gestionnaire d'événement ne démonte pas
    // React : elle remonte en événement « error » de la fenêtre.
    const errors = []
    const onError = (e) => { errors.push(e.error?.message); e.preventDefault() }
    window.addEventListener('error', onError)
    try {
      await render(<TaskMonitor uploadedFile={null} />)
      await choose(selectByLabel("Type d'OS"), 'windows')
      await openAssistant()
      const box = dialog().querySelector('input[type="checkbox"]')
      await click(box)
      // Nouvelle lecture du DOM : un rendu qui aurait planté laisserait
    // l'ancienne case, cochée par le clic natif, détachée du document.
    expect(dialog().querySelector('input[type="checkbox"]').checked).toBe(true)
      expect(errors).toEqual([])
    } finally {
      window.removeEventListener('error', onError)
      spy.mockRestore(); spy2.mockRestore()
    }
  })

  it('Échap ferme la modale et rend le focus au bouton', async () => {
    await render(<TaskMonitor uploadedFile={null} />)
    await choose(selectByLabel("Type d'OS"), 'windows')
    const opener = button("Ouvrir l'assistant Windows")
    opener.focus()
    await openAssistant()
    const d = dialog()
    expect(d.getAttribute('aria-modal')).toBe('true')
    expect(d.contains(document.activeElement)).toBe(true)

    await act(async () => {
      document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(dialog()).toBeNull()
    expect(document.activeElement).toBe(button("Ouvrir l'assistant Windows"))
  })
})

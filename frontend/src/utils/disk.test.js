import { describe, it, expect } from 'vitest'
import {
  DISK_ACCEPT, diskFormatOf, stripDiskExtension, validateDiskFileName, summarizeChecks,
  breadcrumbs, folderLabel, selectionId, PLATFORMS, guestPreparationOutcome,
} from './disk'

describe('diskFormatOf', () => {
  it('reconnaît vmdk et qcow2 sans tenir compte de la casse', () => {
    expect(diskFormatOf('a.vmdk')).toBe('vmdk')
    expect(diskFormatOf('dir/B.QCOW2')).toBe('qcow2')
  })
  it('reconnaît les archives', () => {
    expect(diskFormatOf('a.ova')).toBe('ova')
    expect(diskFormatOf('dump/vzdump-qemu-1.VMA.ZST')).toBe('vzdump')
    expect(diskFormatOf('a.vma.lzo')).toBe('vzdump')
    expect(diskFormatOf('a.zst')).toBeNull()
    expect(diskFormatOf('.vma')).toBeNull()
  })
  it('refuse les autres formats', () => {
    expect(diskFormatOf('a.vhdx')).toBeNull()
    expect(diskFormatOf('a')).toBeNull()
    expect(diskFormatOf('')).toBeNull()
  })
})

describe('stripDiskExtension', () => {
  it('retire le préfixe et l’extension', () => {
    expect(stripDiskExtension('vmdk-uploads/web01.qcow2')).toBe('web01')
    expect(stripDiskExtension('db.VMDK')).toBe('db')
    expect(stripDiskExtension('dump/vzdump-qemu-101-x.vma.zst')).toBe('vzdump-qemu-101-x')
    expect(stripDiskExtension('web.ova')).toBe('web')
  })
})

describe('validateDiskFileName', () => {
  it('accepte les noms usuels (y compris accents)', () => {
    expect(validateDiskFileName('Serveur Évry (prod).vmdk')).toBe('')
    expect(validateDiskFileName('web-01_v2.qcow2')).toBe('')
  })
  it('refuse les extensions non supportées', () => {
    expect(validateDiskFileName('disk.iso')).toMatch(/Format non supporté/)
  })
  it('refuse les noms dangereux', () => {
    expect(validateDiskFileName('../x.vmdk')).toMatch(/invalide/)
    expect(validateDiskFileName('.hidden.vmdk')).toMatch(/invalide/)
  })
  it('expose la liste accept', () => {
    expect(DISK_ACCEPT).toBe('.vmdk,.qcow2,.ova,.vma,.zst,.gz,.lzo')
  })
  it('accepte les archives OVA et vzdump', () => {
    expect(validateDiskFileName('web.ova')).toBe('')
    expect(validateDiskFileName('vzdump-qemu-101-2026_01_01-00_00_00.vma.zst')).toBe('')
    expect(validateDiskFileName('vzdump-lxc-200.tar.zst')).toMatch(/Format non supporté/)
  })
})

describe('summarizeChecks', () => {
  it('trie du plus grave au moins grave et compte', () => {
    const { sorted, counts } = summarizeChecks({
      checks: [
        { code: 'a', level: 'ok' }, { code: 'b', level: 'error' },
        { code: 'c', level: 'warning' }, { code: 'd', level: 'info' },
      ],
    })
    expect(sorted.map(c => c.level)).toEqual(['error', 'warning', 'info', 'ok'])
    expect(counts).toEqual({ error: 1, warning: 1, info: 1, ok: 1 })
  })
  it('gère un rapport absent', () => {
    expect(summarizeChecks(null).sorted).toEqual([])
  })
})

describe('explorateur de buckets', () => {
  it('construit le fil d’Ariane', () => {
    expect(breadcrumbs('')).toEqual([])
    expect(breadcrumbs('pve/images/101/')).toEqual([
      { label: 'pve', prefix: 'pve/' },
      { label: 'images', prefix: 'pve/images/' },
      { label: '101', prefix: 'pve/images/101/' },
    ])
  })
  it('nomme les dossiers et identifie les sélections', () => {
    expect(folderLabel('a/b/')).toBe('b')
    expect(selectionId({ bucket: 'pve', key: 'images/vm-1-disk-0.qcow2' })).toBe('pve/images/vm-1-disk-0.qcow2')
  })
  it('connaît les plateformes', () => {
    expect(Object.keys(PLATFORMS)).toEqual(['vmware', 'proxmox', 'kvm'])
  })
})

describe('guestPreparationOutcome', () => {
  const ready = { available: true, windows_ready: true }
  const linuxOnly = { available: true, windows_ready: false }
  it('prépare Windows automatiquement quand le serveur est prêt', () => {
    expect(guestPreparationOutcome('auto', 'windows', ready)).toBe('yes')
    expect(guestPreparationOutcome('auto', 'linux', ready)).toBe('no')
    expect(guestPreparationOutcome('auto', 'windows', linuxOnly)).toBe('no')
  })
  it('signale un forçage impossible', () => {
    expect(guestPreparationOutcome('virt-v2v', 'windows', linuxOnly)).toBe('unavailable')
    expect(guestPreparationOutcome('virt-v2v', 'linux', linuxOnly)).toBe('yes')
    expect(guestPreparationOutcome('virt-v2v', 'linux', null)).toBe('unavailable')
    expect(guestPreparationOutcome('none', 'windows', ready)).toBe('no')
  })
})

import { describe, it, expect } from 'vitest'
import {
  GIB, formatGo, formatFactor, selectedSources, sourcesLabel, storageVerdict, gaugeSegments, totalSize,
} from './storage'

const storage = (over = {}) => ({
  path: '/data/tmp', total_bytes: 500 * GIB, used_bytes: 270 * GIB, free_bytes: 230 * GIB,
  running_bytes: 44 * GIB, available_bytes: 186 * GIB, factor: 2.5, low: false,
  needed_bytes: 105 * GIB, sources_estimated: 1, ...over,
})
const objects = [{ key: 'vmdk-uploads/srv-erp01.vmdk', size: 42 * GIB }]

describe('formatGo / formatFactor', () => {
  it('écrit les tailles en Go, à la française', () => {
    expect(formatGo(186 * GIB)).toBe('186\u00a0Go')
    expect(formatGo(4.25 * GIB)).toBe('4,3\u00a0Go')
    expect(formatGo(1234 * GIB)).toBe('1\u00a0234\u00a0Go')
    expect(formatGo(-41 * GIB)).toBe('\u221241\u00a0Go')
    expect(formatFactor(2.5)).toBe('2,5')
    expect(formatFactor(4)).toBe('4')
  })
})

describe('selectedSources', () => {
  it('unitaire : taille prise dans la liste S3', () => {
    const s = selectedSources({ mode: 'single', selectedKey: 'vmdk-uploads/srv-erp01.vmdk', s3Objects: objects })
    expect(s).toEqual([{ name: 'vmdk-uploads/srv-erp01.vmdk', size: 42 * GIB }])
    expect(sourcesLabel(s)).toBe('srv-erp01.vmdk')
  })

  it("unitaire : taille prise dans l'upload si la liste ne l'a pas encore", () => {
    const s = selectedSources({
      mode: 'single', selectedKey: 'vmdk-uploads/neuf.vmdk', s3Objects: objects,
      uploadedFile: { s3Key: 'vmdk-uploads/neuf.vmdk', fileSize: 3 * GIB },
    })
    expect(s[0].size).toBe(3 * GIB)
  })

  it('unitaire : clé saisie inconnue → taille null ; rien de saisi → aucune source', () => {
    expect(selectedSources({ mode: 'single', selectedKey: 'autre.vmdk', s3Objects: objects })[0].size).toBeNull()
    expect(selectedSources({ mode: 'single', selectedKey: '  ', s3Objects: objects })).toEqual([])
  })

  it('lot et explorateur', () => {
    const lot = selectedSources({ mode: 'batch', selectedKeys: ['vmdk-uploads/srv-erp01.vmdk', 'x.vmdk'], s3Objects: objects })
    expect(lot.map(s => s.size)).toEqual([42 * GIB, null])
    expect(sourcesLabel(lot)).toBe('Lot de 2 images')
    expect(totalSize(lot)).toBeNull()
    const br = selectedSources({ mode: 'browse', browseSelection: [{ bucket: 'b', key: 'a.ova', size: 7 }] })
    expect(br).toEqual([{ name: 'a.ova', size: 7 }])
  })
})

describe('storageVerdict', () => {
  const src = [{ name: 'srv-erp01.vmdk', size: 42 * GIB }]

  it('assez d’espace', () => {
    expect(storageVerdict(storage(), src)).toEqual({ status: 'ok', needed: 105 * GIB, after: 81 * GIB })
  })

  it('espace insuffisant', () => {
    const v = storageVerdict(storage({ available_bytes: 64 * GIB }), src)
    expect(v.status).toBe('insufficient')
    expect(v.after).toBe(-41 * GIB)
  })

  it('taille inconnue ou extension non estimée → neutre', () => {
    expect(storageVerdict(storage(), [{ name: 'x.vmdk', size: null }]).status).toBe('unknown')
    expect(storageVerdict(storage({ needed_bytes: null, sources_estimated: 0 }), src).status).toBe('unknown')
  })

  it('aucune source', () => {
    expect(storageVerdict(storage(), []).status).toBe('none')
  })
})

describe('gaugeSegments', () => {
  it('occupé, en cours, besoin, bornés à 100 %', () => {
    const seg = gaugeSegments(storage(), 105 * GIB)
    expect(seg.used).toBeCloseTo(54)
    expect(seg.running).toBeCloseTo(8.8)
    expect(seg.need).toBeCloseTo(21)
    const full = gaugeSegments(storage(), 400 * GIB)
    expect(full.used + full.running + full.need).toBeCloseTo(100)
  })
})

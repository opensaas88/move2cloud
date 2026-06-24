import { describe, it, expect } from 'vitest'
import { estimateMonthlyCost, RATES, formatEUR } from './cost'

describe('estimateMonthlyCost', () => {
  it('retourne null sans flavor', () => {
    expect(estimateMonthlyCost(null)).toBeNull()
  })

  it('additionne vCPU + RAM + disque', () => {
    const flavor = { vcpus: 2, ram_mb: 4096, disk_gb: 50 }
    const expected =
      2 * RATES.perVcpu + 4 * RATES.perGbRam + 50 * RATES.perGbDisk
    const cost = estimateMonthlyCost(flavor)
    expect(cost.total).toBeCloseTo(expected, 5)
    expect(cost.breakdown.cpu).toBeCloseTo(2 * RATES.perVcpu, 5)
  })
})

describe('formatEUR', () => {
  it('formate en euros et gère les valeurs nulles', () => {
    expect(formatEUR(null)).toBe('—')
    expect(formatEUR(42)).toContain('€')
  })
})

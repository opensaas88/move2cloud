import { describe, it, expect } from 'vitest'
import { formatSize } from './format'

describe('formatSize', () => {
  it('gère zéro et valeurs invalides', () => {
    expect(formatSize(0)).toBe('0 o')
    expect(formatSize(undefined)).toBe('0 o')
    expect(formatSize(-5)).toBe('0 o')
  })

  it('formate octets / Ko / Mo / Go', () => {
    expect(formatSize(512)).toBe('512.0 o')
    expect(formatSize(1024)).toBe('1.0 Ko')
    expect(formatSize(5 * 1024 * 1024)).toBe('5.0 Mo')
    expect(formatSize(3 * 1024 * 1024 * 1024)).toBe('3.0 Go')
  })
})

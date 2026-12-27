import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, it, expect } from 'vitest'
import { headingSlug, renderGuide } from './renderGuide'

const dir = join(process.cwd(), 'src/guide')
const markdown = readFileSync(join(dir, 'guide-utilisateur.md'), 'utf8')

describe('guide utilisateur', () => {
  it('calcule les ancres comme GitHub', () => {
    expect(headingSlug('Étape 1 : Configuration')).toBe('étape-1--configuration')
    expect(headingSlug("L'essentiel")).toBe('lessentiel')
  })

  it('ne contient aucun lien interne cassé', () => {
    const html = renderGuide(markdown)
    const ids = new Set([...html.matchAll(/<h\d id="([^"]+)"/g)].map(m => m[1]))
    const links = [...html.matchAll(/href="#([^"]+)"/g)].map(m => decodeURIComponent(m[1]))
    expect(links.length).toBeGreaterThan(10)
    expect(links.filter(l => !ids.has(l))).toEqual([])
  })

  it('ne cite que des captures présentes, et les remplace par leur URL servie', () => {
    const sources = [...markdown.matchAll(/\]\((images\/[^)]+)\)/g)].map(m => m[1])
    expect(sources.length).toBe(3)
    expect(sources.filter(s => !existsSync(join(dir, s)))).toEqual([])
    expect(renderGuide('![x](images/a.png)', { './images/a.png': '/assets/a-1.png' }))
      .toContain('src="/assets/a-1.png"')
  })
})

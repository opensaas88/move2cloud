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

  it('rend les deux captures quand une variante Lumière existe', () => {
    const html = renderGuide('![Étape "1" & suite](images/a.png)', {
      './images/a.png': '/assets/a-1.png',
      './images/a-lumiere.png': '/assets/a-lumiere-2.png',
    })
    const imgs = html.match(/<img [^>]*>/g)
    expect(imgs).toHaveLength(2)
    expect(imgs[0]).toContain('class="only-classique"')
    expect(imgs[0]).toContain('src="/assets/a-1.png"')
    expect(imgs[1]).toContain('class="only-lumiere"')
    expect(imgs[1]).toContain('src="/assets/a-lumiere-2.png"')
    for (const img of imgs) {
      expect(img).toContain('alt="Étape &quot;1&quot; &amp; suite"')
    }
  })

  it('garde une seule image, sans classe, quand la variante manque', () => {
    const images = { './images/a.png': '/assets/a-1.png', './images/b-lumiere.png': '/assets/b.png' }
    expect(renderGuide('![x](images/a.png)', images)).toBe('<p><img src="/assets/a-1.png" alt="x"></p>\n')
    // Hors de « .png », la variante n'est pas cherchée : l'image n'est pas doublée.
    expect(renderGuide('![x](images/c.svg)', { './images/c.svg': '/c.svg' }).match(/<img/g)).toHaveLength(1)
  })
})

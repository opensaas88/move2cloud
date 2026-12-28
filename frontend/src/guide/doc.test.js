import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, it, expect } from 'vitest'
import { DOCS, buildDoc } from '../../scripts/build-doc.mjs'

describe('documentation publiée (docs/index.html)', () => {
  const html = buildDoc()

  it('est à jour : sinon, lancer « npm run doc » dans frontend/', () => {
    expect(readFileSync(join(DOCS, 'index.html'), 'utf8') === html).toBe(true)
  })

  it('a des ancres uniques et aucun lien interne cassé', () => {
    const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1])
    expect(ids.filter((id, i) => ids.indexOf(id) !== i)).toEqual([])
    const links = [...html.matchAll(/href="#([^"]+)"/g)].map(m => decodeURIComponent(m[1]))
    expect(links.filter(l => !ids.includes(l))).toEqual([])
  })

  it('ne montre que des captures présentes, toutes décrites', () => {
    const images = [...html.matchAll(/<img src="([^"]+)" alt="([^"]*)"/g)]
    expect(images.length).toBe(html.match(/<img /g).length)
    expect(images.filter(([, src, alt]) => !alt || !existsSync(join(DOCS, src)))).toEqual([])
  })
})

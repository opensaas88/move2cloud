// @vitest-environment jsdom
/**
 * Les deux styles (docs/STYLES.md) : portée des feuilles Lumière, palettes,
 * contrastes, script de `index.html` et bascules de l'en-tête.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import postcss from 'postcss'
import { CLASSIQUE, LUMIERE, LUMIERE_SOMBRE, OK, OK_SOMBRE } from './palette'
import { STYLE_KEY, THEME_KEY } from './style'
import StyleToggles from './StyleToggles'

const FRONTEND = join(__dirname, '../..')
const SHEETS = join(FRONTEND, 'src/lumiere')
const root = document.documentElement

/** Sélecteurs d'une feuille, hors étapes d'animation (les commentaires sont ignorés). */
function selectorsOf(css) {
  const found = []
  postcss.parse(css).walkRules((rule) => {
    if (rule.parent.type === 'atrule' && /keyframes$/.test(rule.parent.name)) return
    // `rule.selectors` ne coupe qu'aux virgules de premier niveau, pas dans :is(a, b).
    found.push(...rule.selectors)
  })
  return found
}

describe('feuilles Lumière', () => {
  const sheets = readdirSync(SHEETS).filter((f) => f.endsWith('.css'))

  it('le relevé des sélecteurs voit les règles imbriquées et les virgules de premier niveau', () => {
    const css = '/* .z {} */ .a:is(b, c), .d { x: y } @media print { .e { x: y } } @keyframes k { from { x: y } }'
    expect(selectorsOf(css)).toEqual(['.a:is(b, c)', '.d', '.e'])
  })

  it('existent', () => expect(sheets).toContain('base.css'))

  it.each(sheets)('%s ne touche pas au style classique', (sheet) => {
    const css = readFileSync(join(SHEETS, sheet), 'utf8')
    expect(selectorsOf(css).filter((s) => !s.startsWith('[data-style="lumiere"]'))).toEqual([])
  })
})

/** Rapport de contraste WCAG entre deux couleurs `#rrggbb`. */
function contrast(a, b) {
  const luminance = (hex) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl
  }
  const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y)
  return (light + 0.05) / (dark + 0.05)
}

describe('palettes', () => {
  it('ont les mêmes nuances dans chaque style', () => {
    const names = Object.keys(CLASSIQUE).sort()
    expect(Object.keys(LUMIERE).sort()).toEqual(names)
    expect(Object.keys(LUMIERE_SOMBRE).sort()).toEqual(names)
    expect(Object.keys(OK_SOMBRE).sort()).toEqual(Object.keys(OK).sort())
  })

  it('le calcul du contraste suit WCAG', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21)
    expect(contrast('#777777', '#ffffff')).toBeCloseTo(4.48, 2)
  })

  const greys = ['gray-400', 'gray-500', 'gray-600', 'gray-900', 'muted']
  const PAIRS = [
    ...greys.flatMap((text) => [[text, 'paper'], [text, 'gray-50']]),
    ['brand-500', 'paper'], ['ink-on', 'brand-500'], ['red-500', 'red-50'],
    ['amber-700', 'amber-50'], ['amber-800', 'amber-50'],
  ]
  const THEMES = [['clair', LUMIERE, OK], ['sombre', LUMIERE_SOMBRE, OK_SOMBRE]]

  it.each(THEMES.flatMap(([theme, palette, ok]) => [
    ...PAIRS.map(([text, bg]) => [theme, text, bg, palette[text], palette[bg]]),
    [theme, 'réussite brand-600', 'brand-50', ok['brand-600'], ok['brand-50']],
    [theme, 'réussite brand-600', 'paper', ok['brand-600'], palette.paper],
  ]))('Lumière %s : %s sur %s tient 4,5:1', (_theme, _text, _bg, text, bg) => {
    expect(contrast(text, bg)).toBeGreaterThanOrEqual(4.5)
  })
})

describe('script de index.html', () => {
  const html = readFileSync(join(FRONTEND, 'index.html'), 'utf8')
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1]
  const run = () => new Function(script)()

  beforeEach(() => {
    localStorage.clear()
    root.setAttribute('data-style', 'lumiere')
    root.setAttribute('data-theme', 'light')
  })

  it('lit les clés de style.js, et elles seules', () => {
    const keys = [...script.matchAll(/getItem\('([^']+)'\)/g)].map((m) => m[1])
    expect(keys.sort()).toEqual([STYLE_KEY, THEME_KEY].sort())
  })

  it('pose les choix enregistrés', () => {
    localStorage.setItem(STYLE_KEY, 'classique')
    localStorage.setItem(THEME_KEY, 'dark')
    run()
    expect(root.dataset).toMatchObject({ style: 'classique', theme: 'dark' })
  })

  it('garde les valeurs par défaut pour une valeur inconnue', () => {
    localStorage.setItem(STYLE_KEY, 'autre')
    run()
    expect(root.dataset).toMatchObject({ style: 'lumiere', theme: 'light' })
  })
})

describe('StyleToggles', () => {
  let host, view
  const styleButton = () => host.querySelector('[data-style-toggle]')
  const themeButton = () => host.querySelector('[data-theme-toggle]')
  const click = (button) => act(() => button.click())

  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true
    localStorage.clear()
    root.setAttribute('data-style', 'lumiere')
    root.setAttribute('data-theme', 'light')
    host = document.body.appendChild(document.createElement('div'))
    view = createRoot(host)
    act(() => view.render(createElement(StyleToggles)))
  })
  afterEach(() => {
    act(() => view.unmount())
    host.remove()
    vi.restoreAllMocks()
  })

  it('change de style, retient le choix et ne montre le thème qu’en Lumière', () => {
    expect(themeButton()).not.toBeNull()
    click(styleButton())
    expect(root.dataset.style).toBe('classique')
    expect(localStorage.getItem(STYLE_KEY)).toBe('classique')
    expect(themeButton()).toBeNull()
    expect(styleButton().getAttribute('aria-label')).toBe('Passer au style Lumière')
    click(styleButton())
    expect(root.dataset.style).toBe('lumiere')
    expect(localStorage.getItem(STYLE_KEY)).toBe('lumiere')
    expect(themeButton()).not.toBeNull()
  })

  it('change de thème et retient le choix', () => {
    click(themeButton())
    expect(root.dataset.theme).toBe('dark')
    expect(localStorage.getItem(THEME_KEY)).toBe('dark')
    expect(themeButton().getAttribute('aria-label')).toBe('Passer au thème clair')
    click(themeButton())
    expect(root.dataset.theme).toBe('light')
    expect(localStorage.getItem(THEME_KEY)).toBe('light')
  })

  it('marche sans stockage : le choix vaut pour la page', () => {
    const refused = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('refusé') })
    click(themeButton())
    click(styleButton())
    expect(refused).toHaveBeenCalledTimes(2)
    expect(root.dataset).toMatchObject({ style: 'classique', theme: 'dark' })
    expect(themeButton()).toBeNull()
  })
})

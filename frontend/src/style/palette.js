/**
 * Palette des deux styles, source unique de `tailwind.config.js`.
 *
 * Les composants gardent leurs classes Tailwind (`bg-brand-500`,
 * `text-gray-400`…). Chaque nuance y est une variable CSS `--p-<nuance>`, dont
 * la valeur dépend de `<html data-style data-theme>` :
 *   - CLASSIQUE : les valeurs d'origine, posées sur `:root` ;
 *   - LUMIERE et LUMIERE_SOMBRE : la refonte, en blanc, gris et noir.
 *
 * `paper` est le blanc des surfaces (`bg-white`), `ink-on` le blanc des textes
 * posés sur l'accent (`text-white`) : les deux divergent en thème sombre.
 */

const shades = (name, values) =>
  Object.fromEntries(Object.entries(values).map(([k, v]) => [`${name}-${k}`, v]))

export const CLASSIQUE = {
  paper: '#ffffff', 'ink-on': '#ffffff', line: '#e6e9ee', muted: '#5b6472',
  navy: '#0f172a', 'navy-light': '#1e293b', 'slate-100': '#f1f5f9', 'indigo-100': '#e0e7ff',
  ...shades('surface', { 50: '#f8fafc', 100: '#f9fafb', 200: '#e6e9ee', 300: '#d5dae1' }),
  ...shades('gray', {
    50: '#f9fafb', 100: '#f3f4f6', 200: '#e5e7eb', 300: '#d1d5db', 400: '#6b7280',
    500: '#5b6472', 600: '#4b5563', 700: '#374151', 800: '#1f2937', 900: '#111827',
  }),
  ...shades('brand', {
    50: '#ecfdf5', 100: '#d1fae5', 200: '#bbf7d0', 300: '#6ee7b7', 400: '#34d399',
    500: '#047857', 600: '#065f46', 700: '#065f46', fill: '#059669',
  }),
  ...shades('accent', { 50: '#eff6ff', 100: '#dbeafe', 400: '#60a5fa', 500: '#3b82f6', 600: '#2563eb' }),
  ...shades('red', {
    50: '#fef2f2', 100: '#fee2e2', 200: '#fecaca', 500: '#ef4444', 600: '#dc2626', 700: '#b91c1c', 800: '#991b1b',
  }),
  ...shades('amber', {
    50: '#fffbeb', 100: '#fef3c7', 300: '#fcd34d', 400: '#fbbf24', 500: '#f59e0b', 600: '#d97706',
    700: '#b45309', 800: '#92400e', 900: '#78350f',
  }),
  ...shades('sky', { 50: '#f0f9ff', 100: '#e0f2fe', 700: '#0369a1' }),
  ...shades('orange', { 50: '#fff7ed', 100: '#ffedd5', 700: '#c2410c' }),
  ...shades('violet', { 50: '#f5f3ff', 100: '#ede9fe', 700: '#6d28d9' }),
  ...shades('ovh', { 50: '#eef0ff', light: '#4458ff', DEFAULT: '#000e9c' }),
}

export const LUMIERE = {
  paper: '#ffffff', 'ink-on': '#ffffff', line: '#dcdce1', muted: '#55555a',
  navy: '#1d1d1f', 'navy-light': '#333336', 'slate-100': '#ececf0', 'indigo-100': '#ececf0',
  ...shades('surface', { 50: '#f5f5f7', 100: '#f5f5f7', 200: '#dcdce1', 300: '#dcdce1' }),
  ...shades('gray', {
    50: '#f5f5f7', 100: '#ececf0', 200: '#dcdce1', 300: '#b9b9c2', 400: '#6a6a70',
    500: '#55555a', 600: '#47474c', 700: '#333336', 800: '#1d1d1f', 900: '#1d1d1f',
  }),
  ...shades('brand', {
    50: '#ececf0', 100: '#d9d9df', 200: '#c9c9d0', 300: '#8d8f96', 400: '#8d8f96',
    500: '#1d1d1f', 600: '#1d1d1f', 700: '#1d1d1f', fill: '#1d1d1f',
  }),
  ...shades('accent', { 50: '#ececf0', 100: '#dcdce1', 400: '#55555a', 500: '#1d1d1f', 600: '#1d1d1f' }),
  ...shades('red', {
    50: '#fbeceb', 100: '#fbeceb', 200: '#f3cfcc', 500: '#b3261e', 600: '#b3261e', 700: '#a3221b', 800: '#8c1d17',
  }),
  ...shades('amber', {
    50: '#fbf1e2', 100: '#f6e4c8', 300: '#e6c48f', 400: '#c98a2b', 500: '#c98a2b', 600: '#8a4b00',
    700: '#8a4b00', 800: '#7a4200', 900: '#6b3a00',
  }),
  ...shades('sky', { 50: '#ececf0', 100: '#ececf0', 700: '#0b5a75' }),
  ...shades('orange', { 50: '#ececf0', 100: '#ececf0', 700: '#8a3f00' }),
  ...shades('violet', { 50: '#ececf0', 100: '#ececf0', 700: '#5b3a8c' }),
  ...shades('ovh', { 50: '#ececf0', light: '#1d1d1f', DEFAULT: '#1d1d1f' }),
}

export const LUMIERE_SOMBRE = {
  paper: '#1a1a1d', 'ink-on': '#1d1d1f', line: '#35353a', muted: '#b9b9c0',
  navy: '#29292d', 'navy-light': '#3b3b40', 'slate-100': '#29292d', 'indigo-100': '#29292d',
  ...shades('surface', { 50: '#232327', 100: '#232327', 200: '#35353a', 300: '#35353a' }),
  ...shades('gray', {
    50: '#232327', 100: '#29292d', 200: '#35353a', 300: '#5a5a61', 400: '#9b9ba3',
    500: '#b9b9c0', 600: '#cfcfd5', 700: '#e3e3e8', 800: '#f5f5f7', 900: '#f5f5f7',
  }),
  ...shades('brand', {
    50: '#29292d', 100: '#35353a', 200: '#4a4a50', 300: '#7d828d', 400: '#9b9ba3',
    500: '#f5f5f7', 600: '#f5f5f7', 700: '#f5f5f7', fill: '#f5f5f7',
  }),
  ...shades('accent', { 50: '#29292d', 100: '#35353a', 400: '#b9b9c0', 500: '#f5f5f7', 600: '#f5f5f7' }),
  ...shades('red', {
    50: '#3a2020', 100: '#3a2020', 200: '#5c2f2d', 500: '#ff9d95', 600: '#ff9d95', 700: '#ffb0a9', 800: '#ffc4bf',
  }),
  ...shades('amber', {
    50: '#352a17', 100: '#4a3a1d', 300: '#6b5428', 400: '#ffcf7d', 500: '#e0a94b', 600: '#ffcf7d',
    700: '#ffcf7d', 800: '#ffdc9f', 900: '#ffe6b8',
  }),
  ...shades('sky', { 50: '#29292d', 100: '#29292d', 700: '#8fd3ee' }),
  ...shades('orange', { 50: '#29292d', 100: '#29292d', 700: '#ffb98a' }),
  ...shades('violet', { 50: '#29292d', 100: '#29292d', 700: '#cdb4f5' }),
  ...shades('ovh', { 50: '#29292d', light: '#f5f5f7', DEFAULT: '#f5f5f7' }),
}

/**
 * Vert de réussite en Lumière : `tone-ok` le rend aux nuances `brand` d'un
 * élément, dont l'accent est noir partout ailleurs.
 */
export const OK = shades('brand', {
  50: '#e5f2ea', 100: '#e5f2ea', 200: '#c4e0cf', 400: '#2f8f57', 500: '#17693a', 600: '#17693a', 700: '#17693a', fill: '#17693a',
})
export const OK_SOMBRE = shades('brand', {
  50: '#1a3024', 100: '#1a3024', 200: '#2b4d39', 400: '#6fdc9a', 500: '#6fdc9a', 600: '#6fdc9a', 700: '#6fdc9a', fill: '#6fdc9a',
})

const channels = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(' ')

/** Déclarations CSS `--p-<nuance>: r v b`, lisibles avec une opacité. */
export const toVars = (palette) =>
  Object.fromEntries(Object.entries(palette).map(([name, hex]) => [`--p-${name}`, channels(hex)]))

/** Couleur Tailwind qui lit la variable d'une nuance. */
const color = (name) => `rgb(var(--p-${name}) / <alpha-value>)`

/** Objet `colors` de Tailwind : une entrée par famille, une par nuance. */
export function tailwindColors() {
  const colors = {}
  for (const name of Object.keys(CLASSIQUE)) {
    if (name === 'paper' || name === 'ink-on') continue
    const at = name.lastIndexOf('-')
    const family = at < 0 ? name : name.slice(0, at)
    const shade = at < 0 ? 'DEFAULT' : name.slice(at + 1)
    colors[family] = { ...colors[family], [shade]: color(name) }
  }
  colors.brand.DEFAULT = color('brand-500')
  return colors
}

export const paperColor = color('paper')
export const inkOnColor = color('ink-on')

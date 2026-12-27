/**
 * Style (« lumiere » ou « classique ») et thème (« light » ou « dark »).
 *
 * Deux réglages du navigateur, portés par `<html data-style data-theme>`. La
 * valeur par défaut est écrite dans `index.html`, dont le script pose aussi le
 * choix enregistré avant le premier affichage. Le thème sombre n'existe qu'en
 * Lumière : l'écran classique reste clair, comme à l'origine.
 */
import { useSyncExternalStore } from 'react'

export const STYLE_KEY = 'cmt.style'
export const THEME_KEY = 'cmt.theme'

const root = () => document.documentElement
const listeners = new Set()

export const currentStyle = () => (root().dataset.style === 'lumiere' ? 'lumiere' : 'classique')
export const currentTheme = () => (root().dataset.theme === 'dark' ? 'dark' : 'light')

function set(attribute, key, value) {
  root().setAttribute(attribute, value)
  try { localStorage.setItem(key, value) } catch { /* stockage refusé : le choix vaut pour la page */ }
  listeners.forEach((notify) => notify())
}

/** @param {'lumiere'|'classique'} value */
export const setStyle = (value) => set('data-style', STYLE_KEY, value)
/** @param {'light'|'dark'} value */
export const setTheme = (value) => set('data-theme', THEME_KEY, value)

function subscribe(notify) {
  listeners.add(notify)
  return () => listeners.delete(notify)
}

/** Style courant ; le composant est rendu de nouveau quand il change. */
export const useStyle = () => useSyncExternalStore(subscribe, currentStyle, () => 'classique')
/** Thème courant (n'a d'effet qu'en Lumière). */
export const useTheme = () => useSyncExternalStore(subscribe, currentTheme, () => 'light')

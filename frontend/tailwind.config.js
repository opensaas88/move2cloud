import plugin from 'tailwindcss/plugin'
import {
  CLASSIQUE, LUMIERE, LUMIERE_SOMBRE, OK, OK_SOMBRE, inkOnColor, paperColor, tailwindColors, toVars,
} from './src/style/palette.js'

/** @type {import('tailwindcss').Config} */

/*
 * Palette alignée sur la DA de la page /offre/ de PBSaaS (pbs-as-a-service,
 * frontend/public/offre/index.html) : accent vert #047857, police système,
 * filets #e6e9ee, texte secondaire #5b6472, sections marine #0f172a,
 * rayons 14/18 px.
 *
 * Les composants utilisent déjà `brand-500` pour l'accent (boutons, icônes)
 * et `brand-600` pour son survol : on remappe ces nuances sur les tokens de
 * la DA plutôt que de réécrire chaque composant. Conséquence à connaître :
 * `brand-500` n'est plus le #10b981 de Tailwind mais l'accent #047857
 * (contraste 5,5:1 sur blanc, AA pour du texte), et `brand-600` est
 * l'accent foncé de la DA.
 *
 * Ces valeurs sont celles du style classique. Le style Lumière donne d'autres
 * valeurs aux mêmes nuances : voir docs/STYLES.md.
 */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        // Police système, comme /offre/ : rien à télécharger.
        sans: ['ui-sans-serif', 'system-ui', '-apple-system', '"Segoe UI"', 'Roboto', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      // Nuances et valeurs des deux styles : src/style/palette.js.
      colors: tailwindColors(),
      backgroundColor: { white: paperColor },
      textColor: { white: inkOnColor },
      boxShadow: {
        card: '0 4px 18px rgba(15, 23, 42, 0.04)',
        'card-hover': '0 10px 30px -12px rgb(15 23 42 / 0.18)',
        cta: '0 4px 14px rgba(4, 120, 87, 0.28)',
        halo: '0 0 0 3px rgba(5, 150, 105, 0.12)',
        modal: '0 24px 60px rgba(15, 23, 42, 0.16)',
      },
      borderRadius: {
        xl: '10px',    // champs et boutons
        da: '14px',    // --radius
        '2xl': '18px', // --radius-lg : cartes
        '3xl': '1.5rem',
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
      },
    },
  },
  plugins: [
    plugin(({ addBase }) => addBase({
      ':root': toVars(CLASSIQUE),
      '[data-style="lumiere"]': toVars(LUMIERE),
      '[data-style="lumiere"][data-theme="dark"]': toVars(LUMIERE_SOMBRE),
      '[data-style="lumiere"] .tone-ok': toVars(OK),
      '[data-style="lumiere"][data-theme="dark"] .tone-ok': toVars(OK_SOMBRE),
    })),
  ],
}

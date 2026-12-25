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
      colors: {
        surface: {
          50:  '#f8fafc',
          100: '#f9fafb',
          200: '#e6e9ee',
          300: '#d5dae1',
        },
        // Accent principal — vert de la DA
        brand: {
          DEFAULT: '#047857',
          50:  '#ecfdf5', // accent-soft
          100: '#d1fae5',
          200: '#bbf7d0', // accent-ring
          300: '#6ee7b7',
          400: '#34d399', // accent-light
          500: '#047857', // accent
          600: '#065f46', // accent-dark
          700: '#065f46',
          fill: '#059669', // accent-fill (focus, barres, puces)
        },
        // Bleu conservé pour l'état « en cours » des tâches (sémantique
        // distincte du vert « terminé ») ; absent de la DA, voir le rapport.
        accent: {
          50:  '#eff6ff',
          100: '#dbeafe',
          400: '#60a5fa',
          500: '#3b82f6',
          600: '#2563eb',
        },
        // Gris secondaires de la DA. gray-400 servait au texte d'aide et ne
        // tenait pas le contraste AA sur blanc (#9ca3af : 2,5:1) ; #6b7280
        // le tient (4,8:1). gray-500 devient le « muted » de la DA.
        gray: {
          400: '#6b7280',
          500: '#5b6472',
        },
        line: '#e6e9ee',
        muted: '#5b6472',
        navy: {
          DEFAULT: '#0f172a',
          light: '#1e293b',
        },
        // Bleu de marque OVHcloud
        ovh: {
          DEFAULT: '#000E9C',
          light: '#4458ff',
          50: '#eef0ff',
        },
      },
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
  plugins: [],
}

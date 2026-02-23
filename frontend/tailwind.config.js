/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"DM Sans"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
      colors: {
        surface: {
          50: '#f8fafc',
          100: '#f0f4f8',
          200: '#e2e8f0',
          800: '#1a202c',
          900: '#0f1419',
          950: '#0a0e14',
        },
        accent: {
          400: '#38bdf8',
          500: '#0ea5e9',
          600: '#0284c7',
        },
        ovh: {
          DEFAULT: '#000E9C',
          light: '#4458ff',
        },
        storage: {
          DEFAULT: '#0ea5e9',
          dark: '#0284c7',
        },
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
      },
    },
  },
  plugins: [],
}

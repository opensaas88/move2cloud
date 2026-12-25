import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Noms d'hôte publics autorisés par le serveur de développement.
// Depuis vite 6.0.9, une requête dont l'en-tête Host n'est pas connu est
// refusée (« Blocked request. This host is not allowed », protection contre le
// DNS rebinding). Le compose sert l'application avec ce serveur : derrière un
// tunnel ou un proxy, déclarer le nom public dans VITE_ALLOWED_HOSTS
// (plusieurs noms séparés par des virgules). Vide : seuls localhost et les IP.
const allowedHosts = (process.env.VITE_ALLOWED_HOSTS || '')
  .split(',')
  .map((h) => h.trim())
  .filter(Boolean)

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts,
    proxy: {
      '/api': {
        target: 'http://backend:8000',
        changeOrigin: true,
      },
    },
  },
})

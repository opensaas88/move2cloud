/**
 * Login — Page de connexion GitHub.
 *
 * Affichée tant que l'utilisateur n'est pas authentifié (lorsque l'OAuth
 * GitHub est activé côté serveur). Le bouton déclenche une redirection pleine
 * page vers le flux OAuth GitHub géré par le backend.
 */

import { Cloud, Github, ShieldCheck } from 'lucide-react'
import { githubLoginUrl } from '../api/client'

export default function Login({ error }) {
  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-md animate-slide-up">
        {/* En-tête */}
        <div className="text-center mb-8">
          <div className="icon-badge w-16 h-16 bg-brand-50 border border-brand-100 mx-auto mb-5">
            <Cloud className="w-8 h-8 text-brand-500" strokeWidth={1.75} />
          </div>
          <h1 className="text-2xl font-bold text-gray-900 tracking-tight">
            Cloud Migration Tool
          </h1>
          <p className="text-[15px] text-gray-400 mt-2">
            Connectez-vous pour migrer vos images VMware vers OVHcloud.
          </p>
        </div>

        {/* Carte de connexion */}
        <div className="card p-7 space-y-5">
          <div className="flex items-center gap-2.5 text-sm text-gray-500">
            <ShieldCheck className="w-4 h-4 text-brand-500" />
            <span>Accès protégé — authentification requise</span>
          </div>

          <a
            href={githubLoginUrl()}
            className="w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
              bg-gray-900 text-white shadow-card hover:bg-black hover:shadow-card-hover
              active:scale-[0.99] flex items-center justify-center gap-2.5"
          >
            <Github className="w-4 h-4" />
            Se connecter avec GitHub
          </a>

          {error && (
            <p className="text-xs text-red-500 bg-red-50 border border-red-100 px-3 py-2 rounded-lg">
              {error}
            </p>
          )}

          <p className="text-[11px] text-gray-400 text-center leading-relaxed">
            Vous serez redirigé vers GitHub pour autoriser l'accès, puis ramené
            ici. Aucune donnée GitHub n'est stockée hormis votre identifiant public.
          </p>
        </div>
      </div>
    </div>
  )
}

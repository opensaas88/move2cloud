/**
 * GuidePage — guide utilisateur, affiché à l'adresse `/?guide`.
 *
 * Page séparée, ouverte dans un nouvel onglet : la consulter n'interrompt pas
 * un envoi de fichier en cours. Accessible sans connexion, car le guide
 * explique aussi comment se connecter ; il ne contient aucune donnée client.
 */
import { useEffect } from 'react'
import { Cloud } from 'lucide-react'
import guide from './guide-utilisateur.md?raw'
import { renderGuide } from './renderGuide'
import StyleToggles from '../style/StyleToggles'
import './guide.css'

const images = import.meta.glob('./images/*.png', { eager: true, query: '?url', import: 'default' })
const html = renderGuide(guide, images)

export default function GuidePage() {
  useEffect(() => {
    document.title = 'Guide utilisateur — Cloud Migration'
    // Le navigateur a cherché l'ancre avant que la page soit rendue.
    const id = decodeURIComponent(window.location.hash.slice(1))
    if (id) document.getElementById(id)?.scrollIntoView()
  }, [])

  return (
    <div className="guide-page min-h-screen bg-white">
      <header className="guide-header border-b border-line">
        <div className="guide-bar max-w-[860px] mx-auto px-4 sm:px-6 h-16 flex items-center gap-2.5">
          <span className="icon-badge w-[34px] h-[34px] bg-brand-500 text-white flex-none" aria-hidden="true">
            <Cloud className="w-[18px] h-[18px]" />
          </span>
          <span className="guide-brand text-base font-black tracking-tight text-gray-900">Cloud Migration</span>
          <span className="flex-1" />
          <a href="/" className="guide-open text-[13px] font-semibold text-brand-500 hover:underline">Ouvrir l'application</a>
          <StyleToggles />
        </div>
      </header>
      {/* Contenu de confiance : fichier du dépôt, figé au build. */}
      <main className="guide max-w-[860px] mx-auto px-4 sm:px-6 py-8" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  )
}

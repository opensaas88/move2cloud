/**
 * WindowsSheet — fiche « Migration d'une VM Windows » de l'écran Conversion.
 *
 * Affichée par TaskMonitor quand le type d'OS vaut Windows. Elle résume
 * l'état réel du formulaire (bus disque, préparation virt-v2v, firmware),
 * l'avancement de la checklist de l'image, et ouvre l'assistant en trois
 * étapes. L'assistant est chargé à la demande (React.lazy) : un utilisateur
 * qui ne migre que du Linux ne télécharge jamais son code.
 */

import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Loader2, Printer } from 'lucide-react'
import {
  CHECKLIST_IDS, loadChecked, saveChecked, windowsChips, settingsRows, printableHtml,
} from '../utils/windowsChecklist'

const WindowsAssistant = lazy(() => import('./WindowsAssistant'))

/** Logo Windows (quatre carreaux), décoratif. */
export function WindowsLogo({ className = 'w-[18px] h-[18px]' }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M3 5.5 10.5 4.5v7H3zM11.5 4.4 21 3v8.5h-9.5zM3 12.5h7.5v7L3 18.5zM11.5 12.5H21V21l-9.5-1.4z" />
    </svg>
  )
}

/**
 * Cases cochées d'une image, relues quand l'image change et enregistrées
 * à chaque modification.
 * @param {string} imageKey clé S3 ou nom de l'image
 * @returns {[string[], (id: string) => void]}
 */
export function useWindowsChecklist(imageKey) {
  const [checked, setChecked] = useState(() => loadChecked(imageKey))
  useEffect(() => { setChecked(loadChecked(imageKey)) }, [imageKey])
  const toggle = (id) => {
    const next = checked.includes(id) ? checked.filter(x => x !== id) : [...checked, id]
    setChecked(next)
    saveChecked(imageKey, next)
  }
  return [checked, toggle]
}

/**
 * @param {object} props
 * @param {string} props.imageKey   clé de persistance (clé S3 ou nom d'image)
 * @param {string} props.imageLabel libellé affiché (nom de fichier ou « 3 images »)
 * @param {string} props.osType
 * @param {string} props.diskBus
 * @param {string} props.firmware
 * @param {string} props.guestPreparation
 * @param {object|null} props.caps  capacités virt-v2v du serveur
 * @param {(s: {diskBus: string, guestPreparation: string, firmware: string}) => void} props.onApply
 */
export default function WindowsSheet({ imageKey, imageLabel, osType, diskBus, firmware, guestPreparation, caps, onApply }) {
  const [checked, toggle] = useWindowsChecklist(imageKey)
  const [open, setOpen] = useState(false)
  const [printBlocked, setPrintBlocked] = useState(false)
  const openerRef = useRef(null)
  const state = { osType, diskBus, firmware, guestPreparation, caps }
  const chips = windowsChips(state, checked)
  const done = checked.length
  const total = CHECKLIST_IDS.length

  // Vue imprimable dans une fenêtre dédiée : la page de l'application,
  // avec son en-tête collant et ses formulaires, s'imprime mal.
  const handlePrint = () => {
    const w = window.open('', '_blank', 'width=820,height=900')
    if (!w) { setPrintBlocked(true); return }
    setPrintBlocked(false)
    w.document.open()
    w.document.write(printableHtml(imageLabel, checked, settingsRows(state)))
    w.document.close()
    w.focus()
    w.print()
  }

  const close = () => {
    setOpen(false)
    // Rendre le focus au bouton qui a ouvert l'assistant.
    openerRef.current?.focus()
  }

  return (
    <div role="region" aria-label="Fiche Windows"
      className="win-sheet col-span-2 border border-brand-200 bg-brand-50 rounded-da p-3.5">
      <div className="win-title flex items-center gap-2 font-black text-sm text-brand-600">
        <WindowsLogo /> Migration d'une VM Windows
      </div>
      <p className="win-lede text-[12.5px] text-brand-600 mt-1 mb-2.5">
        Quelques points à régler sur la VM avant l'export, puis à vérifier au premier démarrage.
      </p>
      <ul className="flex flex-wrap gap-1.5 mb-2.5" aria-label="État des réglages Windows">
        {chips.map(c => (
          <li key={c.label}
            className={`win-chip inline-flex items-center gap-1 text-[11.5px] font-bold px-2 py-0.5 rounded-full border
              ${c.level === 'ok'
                ? 'tone-ok bg-white border-brand-200 text-brand-600'
                : 'bg-amber-50 border-amber-300 text-amber-800'}`}>
            <span aria-hidden="true" className={c.level === 'ok' ? 'text-brand-fill' : 'font-black'}>
              {c.level === 'ok' ? '✓' : '!'}
            </span>
            <span className="sr-only">{c.level === 'ok' ? 'OK : ' : 'À vérifier : '}</span>
            {c.label}
          </li>
        ))}
      </ul>
      <div className="win-progress flex items-center gap-2.5 text-xs font-bold text-brand-600 mb-3">
        <span>Checklist : {done} / {total}</span>
        <div className="flex-1 h-1.5 rounded bg-brand-100 overflow-hidden" role="progressbar"
          aria-label="Avancement de la checklist Windows" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
          <div className="h-full bg-brand-fill transition-all" style={{ width: `${(100 * done) / total}%` }} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <button ref={openerRef} type="button" className="btn btn-primary" onClick={() => setOpen(true)}
          aria-haspopup="dialog">
          Ouvrir l'assistant Windows
        </button>
        <button type="button" className="btn btn-secondary" onClick={handlePrint}>
          <Printer className="w-4 h-4" aria-hidden="true" /> Imprimer la fiche
        </button>
      </div>
      {printBlocked && (
        <p role="status" className="win-blocked text-[11.5px] text-amber-800 mt-2">
          La fenêtre d'impression a été bloquée par le navigateur : autorisez les fenêtres pour ce site.
        </p>
      )}
      {open && (
        <Suspense fallback={
          <div className="win-veil fixed inset-0 z-50 grid place-items-center bg-navy/40" role="status">
            <Loader2 className="w-6 h-6 text-white animate-spin" aria-label="Chargement de l'assistant" />
          </div>
        }>
          <WindowsAssistant
            imageLabel={imageLabel}
            state={state}
            checked={checked}
            onToggle={toggle}
            onApply={onApply}
            onClose={close}
          />
        </Suspense>
      )}
    </div>
  )
}

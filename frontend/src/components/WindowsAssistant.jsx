/**
 * WindowsAssistant — assistant en trois étapes pour migrer une VM Windows.
 *
 * Modale accessible (role="dialog", aria-modal, focus piégé, Échap pour
 * fermer ; le retour du focus au bouton d'ouverture est fait par
 * WindowsSheet). Chargé à la demande par WindowsSheet via React.lazy.
 *
 * Étapes : « Avant l'export » (sur la VM VMware), « Réglages » (calculés
 * à partir de l'état réel du formulaire et des capacités virt-v2v du
 * serveur), « Premier démarrage » (dans OpenStack). Les textes viennent de
 * la maquette validée ; les données sont dans utils/windowsChecklist.js.
 */

import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X, AlertTriangle, Check } from 'lucide-react'
import { WINDOWS_STEPS, recommendedSettings, settingsRows, segments } from '../utils/windowsChecklist'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** Texte avec ses passages `code` et **gras**. */
function Rich({ text }) {
  return segments(text).map((s, i) =>
    s.code ? <code key={i}>{s.t}</code> : s.strong ? <b key={i}>{s.t}</b> : <span key={i}>{s.t}</span>)
}

/**
 * @param {object} props
 * @param {string} props.imageLabel
 * @param {{osType: string, diskBus: string, firmware: string, guestPreparation: string, caps: object|null}} props.state
 * @param {string[]} props.checked
 * @param {(id: string) => void} props.onToggle
 * @param {(s: object) => void} props.onApply
 * @param {() => void} props.onClose
 */
export default function WindowsAssistant({ imageLabel, state, checked, onToggle, onApply, onClose }) {
  const [step, setStep] = useState(0)
  const [applied, setApplied] = useState(false)
  const dialogRef = useRef(null)
  const uid = useId()
  const titleId = `${uid}-titre`
  const current = WINDOWS_STEPS[step]

  // Focus initial dans la modale, et page derrière figée.
  useEffect(() => {
    const first = dialogRef.current?.querySelector(FOCUSABLE)
    first?.focus()
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prevOverflow }
  }, [])

  // Échap ferme ; Tab et Maj+Tab restent dans la modale.
  const onKeyDown = (e) => {
    if (e.key === 'Escape') {
      e.stopPropagation()
      onClose()
      return
    }
    if (e.key !== 'Tab') return
    const nodes = [...dialogRef.current.querySelectorAll(FOCUSABLE)]
    if (nodes.length === 0) return
    const first = nodes[0]
    const last = nodes[nodes.length - 1]
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
  }

  const stepDone = (i) => {
    const items = WINDOWS_STEPS[i].items
    return items.length > 0 && items.every(it => checked.includes(it.id))
  }

  const apply = () => {
    onApply(recommendedSettings(state.caps))
    setApplied(true)
  }

  const go = (i) => setStep(Math.max(0, Math.min(WINDOWS_STEPS.length - 1, i)))

  // Flèches gauche/droite entre onglets (motif ARIA des onglets).
  const onTabKey = (e, i) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
    e.preventDefault()
    const n = WINDOWS_STEPS.length
    const next = (i + (e.key === 'ArrowRight' ? 1 : n - 1)) % n
    go(next)
    dialogRef.current?.querySelectorAll('[role="tab"]')[next]?.focus()
  }

  // Portail vers <body> : TaskMonitor est animé (transform), ce qui ferait
  // d'un `position: fixed` un positionnement relatif à sa carte.
  return createPortal(
    <div className="win-veil fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 bg-navy/50"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId}
        onKeyDown={onKeyDown}
        className="assist w-full max-w-[720px] max-h-full flex flex-col bg-white border border-line rounded-2xl shadow-modal overflow-hidden">

        {/* En-tête marine */}
        <div className="assist-head flex items-start justify-between gap-3 px-5 sm:px-[22px] py-[18px] bg-navy text-white">
          <div className="min-w-0">
            <p className="assist-eyebrow text-[11px] font-extrabold uppercase tracking-[0.1em] text-brand-400">Assistant</p>
            <h2 id={titleId} className="text-[19px] font-black tracking-tight">Migration d'une VM Windows</h2>
            <p className="assist-image text-[12.5px] text-white/65 truncate">{imageLabel}</p>
          </div>
          <button type="button" aria-label="Fermer" onClick={onClose}
            className="assist-close text-white/70 hover:text-white rounded-lg p-1 -m-1">
            <X className="w-5 h-5" aria-hidden="true" />
          </button>
        </div>

        {/* Stepper */}
        <div role="tablist" aria-label="Étapes de l'assistant"
          className="assist-steps flex px-3 sm:px-[22px] py-3 border-b border-line bg-surface-100">
          {WINDOWS_STEPS.map((s, i) => {
            const on = i === step
            const done = !on && stepDone(i)
            return (
              <button key={s.id} type="button" role="tab" id={`${uid}-tab-${i}`}
                aria-selected={on} aria-controls={`${uid}-pane-${i}`} tabIndex={on ? 0 : -1}
                onClick={() => go(i)} onKeyDown={(e) => onTabKey(e, i)}
                className={`flex-1 flex items-center gap-2.5 text-left text-xs text-muted min-w-0
                  ${i > 0 ? 'border-l border-line pl-2.5 sm:pl-3.5' : ''}`}>
                <span className={`assist-num w-7 h-7 rounded-[9px] grid place-items-center font-black text-xs flex-none
                  ${on ? 'bg-brand-500 text-white' : done ? 'tone-ok bg-brand-50 text-brand-500' : 'bg-gray-200 text-gray-600'}`}>
                  {done ? <Check className="w-3.5 h-3.5" strokeWidth={3} aria-label="terminée" /> : i + 1}
                </span>
                <span className="min-w-0">
                  <b className="block text-[13px] text-gray-900 leading-tight">{s.title}</b>
                  <span className="hidden sm:block">{s.hint}</span>
                </span>
              </button>
            )
          })}
        </div>

        {/* Volet de l'étape */}
        <div role="tabpanel" id={`${uid}-pane-${step}`} aria-labelledby={`${uid}-tab-${step}`}
          className="assist-body px-5 sm:px-[22px] py-[18px] overflow-auto flex-1 min-h-0">
          <p className="assist-intro text-[13px] text-muted mb-3"><Rich text={current.intro} /></p>

          {current.items.map(it => (
            <label key={it.id}
              className={`assist-item flex gap-3 px-3 py-[11px] mb-2 border border-line rounded-xl cursor-pointer hover:border-brand-200
                ${it.blocking ? 'border-l-[3px] border-l-amber-500' : ''}`}>
              <input type="checkbox" checked={checked.includes(it.id)} onChange={() => onToggle(it.id)}
                className="mt-[3px] w-4 h-4 flex-none accent-brand-fill" />
              <span>
                <b className="block text-[13.5px] text-gray-900">
                  {it.title}
                  {it.blocking && (
                    <span className="assist-flag inline-block ml-1.5 align-[1px] text-[10.5px] font-extrabold uppercase tracking-[0.04em]
                      px-1.5 rounded-[5px] bg-amber-100 text-amber-800">bloquant</span>
                  )}
                </b>
                <span className="text-[12.5px] text-muted"><Rich text={it.text} /></span>
              </span>
            </label>
          ))}

          {current.id === 'reglages' && (
            <>
              <dl className="assist-settings grid grid-cols-[1fr_auto] sm:grid-cols-[180px_1fr_auto] border border-line rounded-xl overflow-hidden mb-3 text-[13px]">
                {settingsRows(state).map((r, i) => (
                  <div key={r.key} className={`contents`}>
                    <dt className={`col-span-2 sm:col-span-1 px-3 py-2 font-bold text-muted bg-surface-100 ${i ? 'border-t border-line' : ''}`}>
                      {r.label}
                    </dt>
                    <dd className={`px-3 py-2 ${i ? 'sm:border-t border-line' : ''}`}><Rich text={r.value} /></dd>
                    <dd className={`px-3 py-2 text-xs font-extrabold whitespace-nowrap ${r.warn ? 'text-amber-700' : 'tone-ok text-brand-500'}
                      ${i ? 'sm:border-t border-line' : ''}`}>{r.status}</dd>
                  </div>
                ))}
              </dl>
              <div className="assist-warning flex gap-2.5 px-3 py-2.5 rounded-xl bg-amber-50 border border-amber-300 text-[12.5px] text-amber-900 mb-3">
                <AlertTriangle className="w-4 h-4 flex-none mt-0.5" aria-hidden="true" />
                <span>
                  Sans préparation virt-v2v, un Windows sur bus VirtIO ne démarre pas (écran bleu
                  INACCESSIBLE_BOOT_DEVICE). Repli possible : bus <b>IDE</b>, plus lent, puis installation
                  manuelle des pilotes.
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <button type="button" className="btn btn-primary" onClick={apply}>
                  Appliquer les réglages recommandés
                </button>
                <span role="status" className="assist-applied tone-ok text-xs font-bold text-brand-600">
                  {applied ? 'Réglages reportés dans le formulaire.' : ''}
                </span>
              </div>
            </>
          )}
        </div>

        {/* Pied */}
        <div className="assist-foot flex flex-wrap items-center justify-between gap-2.5 px-5 sm:px-[22px] py-3.5 border-t border-line bg-surface-100">
          <small className="text-xs text-muted">Progression gardée dans ce navigateur pour cette image.</small>
          <div className="flex gap-2">
            <button type="button" className="btn btn-secondary" onClick={() => go(step - 1)} disabled={step === 0}>
              Précédent
            </button>
            {step < WINDOWS_STEPS.length - 1 ? (
              <button type="button" className="btn btn-primary" onClick={() => go(step + 1)}>Suivant</button>
            ) : (
              <button type="button" className="btn btn-primary" onClick={onClose}>Terminer</button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}

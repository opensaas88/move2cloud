/**
 * StorageCard — carte « Disque de conversion » de l'écran Conversion, et le
 * hook `useDiskStorage` qui l'alimente.
 *
 * Montre l'espace du répertoire de travail du conteneur (TEMP_DIR) et vérifie,
 * pour la source choisie, la règle déjà appliquée par le backend au lancement
 * (taille × 2,5, davantage pour une archive). Source : maquette validée
 * `audit/80-mockups/cloud-migration/connexion-locale-volumetrie.html`, § 2.
 *
 * La carte prévient ; le contrôle du serveur (`_check_disk_space`) reste la
 * vraie garde. Si la volumétrie est indisponible, rien n'est bloqué.
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { getSystemStorage } from '../api/client'
import {
  formatAgo, formatFactor, formatGo, gaugeSegments, sourcesLabel, storageVerdict, totalSize,
} from '../utils/storage'
import { missingWindowsTools } from '../utils/disk'

const REFRESH_MS = 60_000

/**
 * Charge la volumétrie, et le besoin des `sources` quand toutes leurs tailles
 * sont connues. Rafraîchit toutes les 60 s et à chaque changement de sources.
 *
 * @param {Array<{name: string, size: number|null}>} sources
 * @returns {{storage: object|null, current: boolean, error: boolean, loading: boolean,
 *   updatedAt: number|null, refresh: () => void}}
 *   `current` : la réponse correspond aux sources affichées (sinon calcul en cours).
 */
export function useDiskStorage(sources) {
  const known = totalSize(sources) !== null
  const key = known ? sources.map(s => `${s.name}\u0000${s.size}`).join('\u0001') : ''
  const [state, setState] = useState({ storage: null, key: null, error: false, loading: true, updatedAt: null })
  const seq = useRef(0)

  const refresh = useCallback(() => {
    const id = ++seq.current
    setState(s => ({ ...s, loading: true }))
    getSystemStorage(known ? sources : [])
      .then(res => {
        if (id !== seq.current) return // réponse dépassée par une plus récente
        setState({ storage: res.data, key, error: false, loading: false, updatedAt: Date.now() })
      })
      .catch(() => {
        if (id !== seq.current) return
        setState(s => ({ ...s, key, error: true, loading: false }))
      })
    // `sources` est résumé par `key` : pas de nouvel appel à chaque rendu.
  }, [key])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, REFRESH_MS)
    return () => clearInterval(timer)
  }, [refresh])

  return { ...state, current: state.key === key, refresh }
}

/**
 * Verdict à partir de l'état du hook : `pending` tant que la réponse ne
 * correspond pas aux sources affichées, `error` si la volumétrie a échoué.
 */
export function diskVerdict(disk, sources) {
  if (disk.error && !disk.storage) return { status: 'error', needed: null, after: null }
  if (sources.length && !disk.current) return { status: 'pending', needed: null, after: null }
  return storageVerdict(disk.storage, sources)
}

/**
 * @param {object} props
 * @param {ReturnType<typeof useDiskStorage>} props.disk
 * @param {Array<{name: string, size: number|null}>} props.sources
 * @param {object|null|undefined} props.caps  capacités virt-v2v ; `undefined` pendant la lecture, `null` si elle a échoué
 * @param {() => void} props.onRefreshCaps    relit ces capacités (bouton « Actualiser »)
 */
export default function StorageCard({ disk, sources, caps, onRefreshCaps }) {
  const { storage, error, loading, updatedAt, refresh } = disk
  const verdict = diskVerdict(disk, sources)
  const [now, setNow] = useState(Date.now())

  // « actualisé il y a N s » : horloge locale, sans appel réseau.
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 5000)
    return () => clearInterval(t)
  }, [])

  const size = totalSize(sources)
  const label = sourcesLabel(sources)
  const seg = gaugeSegments(storage, verdict.needed)
  const path = storage?.path

  return (
    <section className="storage-card card p-5 sm:p-6" aria-labelledby="storage-card-title" data-testid="storage-card">
      <p className="eyebrow mb-1">Espace de travail du conteneur</p>
      <h3 id="storage-card-title" className="conv-title text-lg font-black tracking-tight text-gray-900">
        Disque de conversion
      </h3>
      <p className="storage-path text-[12.5px] text-muted mt-0.5">
        {path && <code>{path}</code>}
        {path && updatedAt && ' · '}
        {updatedAt && `actualisé ${formatAgo(now - updatedAt)}`}
      </p>

      {storage ? (
        <>
          <p className="storage-free flex items-baseline gap-2 mt-1.5">
            <b className="text-[28px] font-black tracking-tight text-gray-900">{formatGo(storage.available_bytes)}</b>
            <span className="text-muted">libres sur {formatGo(storage.total_bytes)}</span>
          </p>

          <div
            className="gauge-track h-3.5 rounded-[7px] overflow-hidden flex mt-3 mb-2"
            role="img"
            aria-label={
              `Occupation du disque : ${formatGo(storage.used_bytes)} occupés, `
              + `${formatGo(storage.running_bytes)} réservés par les conversions en cours`
              + (verdict.needed ? `, ${formatGo(verdict.needed)} pour cette migration` : '')
              + ` sur ${formatGo(storage.total_bytes)}.`
            }
          >
            <i className="block h-full gauge-fill gauge-used" style={{ width: `${seg.used}%` }} />
            <i className="block h-full gauge-fill gauge-running" style={{ width: `${seg.running}%` }} />
            <i className="block h-full gauge-need" style={{ width: `${seg.need}%` }} />
          </div>
          <ul className="storage-legend flex flex-wrap gap-x-3.5 gap-y-1 text-xs text-muted" aria-hidden="true">
            <li className="legend-dot gauge-used">Occupé : {formatGo(storage.used_bytes)}</li>
            <li className="legend-dot gauge-running">
              Conversions en cours : {formatGo(storage.running_bytes)}
              {storage.running_unestimated > 0 && ` (+ ${storage.running_unestimated} non estimée${storage.running_unestimated > 1 ? 's' : ''})`}
            </li>
            {verdict.needed !== null && (
              <li className="legend-dot gauge-wanted">
                Besoin de cette migration : {formatGo(verdict.needed)}
              </li>
            )}
          </ul>

          <dl className="rows mt-3.5">
            <div>
              <dt>Source sélectionnée</dt>
              <dd>
                {label ? (
                  <><code>{label}</code>{' · '}{size !== null ? formatGo(size) : 'taille inconnue'}</>
                ) : '—'}
              </dd>
            </div>
            <div>
              <dt>
                Besoin estimé (source + QCOW2, × {formatFactor(
                  verdict.needed && size ? verdict.needed / size : storage.factor,
                )})
              </dt>
              <dd><b>{verdict.needed !== null ? formatGo(verdict.needed) : '—'}</b></dd>
            </div>
            <div>
              <dt>Libre après cette migration</dt>
              <dd>
                <b className={verdict.after !== null && verdict.after < 0 ? 'text-red-700' : undefined}>
                  {verdict.after !== null ? formatGo(verdict.after) : '—'}
                </b>
              </dd>
            </div>
          </dl>
        </>
      ) : (
        <p className="text-sm text-muted mt-3">
          {error ? 'Volumétrie indisponible pour le moment.' : 'Lecture de la volumétrie…'}
        </p>
      )}

      <Verdict verdict={verdict} storage={storage} />
      <WindowsTools caps={caps} />

      <div className="flex gap-2 mt-3">
        <button type="button" className="btn btn-secondary" disabled={loading}
          onClick={() => { refresh(); onRefreshCaps() }}>
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
          Actualiser
        </button>
      </div>
    </section>
  )
}

/**
 * État des outils de migration Windows du serveur, visible avant même de choisir
 * une VM : sans pilotes VirtIO injectés, un Windows importé ne démarre pas.
 */
function WindowsTools({ caps }) {
  const missing = caps ? missingWindowsTools(caps) : []
  const state = caps === undefined ? 'pending' : caps === null ? 'unknown' : missing.length ? 'missing' : 'ready'
  const { cls, mark, text } = {
    pending: { cls: 'text-muted', text: 'vérification…' },
    unknown: { cls: 'text-muted', text: 'état inconnu' },
    missing: { cls: 'text-amber-800', mark: '!', text: 'absents' },
    ready: { cls: 'tone-ok text-brand-600', mark: '✓', text: 'installés' },
  }[state]
  return (
    <div className="storage-windows mt-3.5 pt-3.5 border-t border-line text-[13px]" role="status" data-windows={state}>
      <p className="flex justify-between gap-3">
        <span className="text-muted">Pilotes pour VM Windows</span>
        <b className={`flex-none ${cls}`}>{mark && <span aria-hidden="true">{mark} </span>}{text}</b>
      </p>
      {state === 'missing' && (
        <p className="conv-hint text-[12.5px] text-muted mt-1">
          Il manque {missing.join(', ')} : une VM Windows serait importée sans pilotes et risque de ne pas
          démarrer. Les VM Linux ne sont pas concernées. Sur le serveur :{' '}
          <code>{missing.includes('virt-v2v') ? 'docker compose build backend' : './scripts/fetch-v2v-tools.sh'}</code>
        </p>
      )}
      {state === 'ready' && !caps.kvm && (
        <p className="conv-hint text-[12.5px] text-muted mt-1">Serveur sans accélération KVM : préparation plus lente.</p>
      )}
    </div>
  )
}

/** Encadré du verdict (`role="status"` : annoncé quand il change). */
function Verdict({ verdict, storage }) {
  const base = 'conv-note flex gap-2.5 p-3 rounded-xl mt-3.5 text-[13px]'
  let body
  if (verdict.status === 'ok') {
    body = (
      <div className={`${base} bg-brand-50 border border-brand-200 text-brand-600 tone-ok`} data-verdict="ok">
        <span aria-hidden="true">✓</span>
        <span>Assez d'espace pour lancer cette conversion.</span>
      </div>
    )
  } else if (verdict.status === 'insufficient') {
    body = (
      <div className={`${base} bg-red-50 border border-red-200 text-red-800`} data-verdict="insufficient">
        <span aria-hidden="true">✕</span>
        <span>
          <b>Espace insuffisant</b> : {formatGo(verdict.needed)} nécessaires,{' '}
          {formatGo(storage.available_bytes)} libres. Le bouton « Convertir » est désactivé ;
          libérez de la place ou agrandissez le volume monté sur <code>{storage.path}</code>.
        </span>
      </div>
    )
  } else {
    const text = {
      none: "Choisissez une source pour estimer l'espace nécessaire.",
      unknown: "Taille de la source inconnue : l'espace nécessaire sera vérifié par le serveur au lancement.",
      pending: "Calcul de l'espace nécessaire…",
      error: "Volumétrie indisponible : l'espace nécessaire sera vérifié par le serveur au lancement.",
    }[verdict.status]
    body = (
      <div className={`${base} bg-gray-50 border border-line text-muted`} data-verdict={verdict.status}>
        <span>{text}</span>
      </div>
    )
  }
  return <div role="status">{body}</div>
}

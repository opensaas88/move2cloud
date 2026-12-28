/**
 * TaskMonitor — Suivi en temps réel des tâches de conversion.
 *
 * Reçoit l'avancement en temps réel via Server-Sent Events (EventSource).
 * Bascule automatiquement sur un polling de secours (toutes les 2,5 s) si
 * le flux SSE échoue. Affiche une barre de progression avec les étapes du
 * pipeline (Download → Convert → Upload Glance) et le détail des contrôles
 * de compatibilité (source VMDK/QCOW2 → OVHcloud).
 */

import { useState, useEffect, useRef, useMemo } from 'react'
import {
  Play, RefreshCw, CheckCircle2, XCircle,
  Download, Cog, CloudUpload, Loader2, ArrowRight, Sparkles,
  AlertTriangle, Monitor, Wallet, FileText, Layers, File, ListChecks, ShieldCheck,
  FolderSearch
} from 'lucide-react'
import {
  startConversion, getTaskStatus, taskEventsUrl, taskReportUrl,
  listS3Objects, listFlavors, listTasks, getCapabilities,
} from '../api/client'
import { estimateMonthlyCost, formatEUR } from '../utils/cost'
import { apiErrorMessage } from '../utils/errors'
import { formatDuration, hasActiveTask, mergeTaskList, restoreTaskList } from '../utils/format'
import {
  CHECK_LEVELS, FORMAT_LABELS, PLATFORMS, guestPreparationOutcome, missingWindowsTools,
  stripDiskExtension, summarizeChecks,
} from '../utils/disk'
import BucketBrowser from './BucketBrowser'
import WindowsSheet from './WindowsSheet'
import StorageCard, { diskVerdict, useDiskStorage } from './StorageCard'
import { selectedSources } from '../utils/storage'

const TERMINAL = ['completed', 'failed']

// Mapping des statuts vers les étapes visuelles
const STEPS = [
  { key: 'downloading',      label: 'Téléchargement OVH', icon: Download },
  { key: 'converting',       label: 'Conversion QCOW2',   icon: Cog },
  { key: 'uploading_glance', label: 'Import Glance',      icon: CloudUpload },
]

/** Couleur de texte selon le statut */
function statusColor(status) {
  switch (status) {
    case 'completed': return 'text-brand-600 tone-ok'
    case 'failed':    return 'text-red-500'
    case 'pending':   return 'text-gray-400'
    default:          return 'text-accent-500'
  }
}

export default function TaskMonitor({ uploadedFile }) {
  // ── État ───────────────────────────────────
  const [s3Objects, setS3Objects] = useState([])
  const [selectedKey, setSelectedKey] = useState('')
  const [imageName, setImageName] = useState('')
  const [minDiskGb, setMinDiskGb] = useState(50)
  const [minRamMb, setMinRamMb] = useState(0)
  const [diskBus, setDiskBus] = useState('scsi')
  const [osType, setOsType] = useState('linux')
  const [firmware, setFirmware] = useState('auto')
  const [guestPreparation, setGuestPreparation] = useState('auto')
  // Capacités virt-v2v du serveur : `undefined` pendant la lecture, `null` si elle a échoué.
  const [v2vCaps, setV2vCaps] = useState(undefined)
  // Panneaux de contrôles ouverts/fermés par l'utilisateur (task_id → bool),
  // conservés entre les mises à jour SSE qui re-rendent les cartes.
  const [openChecks, setOpenChecks] = useState({})
  const [flavors, setFlavors] = useState([])
  const [selectedFlavor, setSelectedFlavor] = useState(null)
  const [flavorsLoading, setFlavorsLoading] = useState(false)
  const [launching, setLaunching] = useState(false)
  // Lancements refusés par le serveur : [{ name, message }]
  const [launchErrors, setLaunchErrors] = useState([])
  const [tasks, setTasks] = useState([]) // Liste des tâches actives
  // Dernière liste rendue, lisible depuis les callbacks de timers (polling du lot).
  const tasksRef = useRef([])
  useEffect(() => { tasksRef.current = tasks }, [tasks])
  const eventSourcesRef = useRef({})     // task_id → EventSource (SSE)
  const pollTimersRef = useRef({})       // task_id → interval (polling de secours)

  // ── Migration par lot ──
  const [mode, setMode] = useState('single')        // 'single' | 'batch' | 'browse'
  const [selectedKeys, setSelectedKeys] = useState([]) // clés S3 cochées
  const [browseSelection, setBrowseSelection] = useState([]) // images choisies dans l'explorateur
  const [imageSuffix, setImageSuffix] = useState('-migrated')

  // ── Disque de conversion ───────────────────
  // Sources choisies (taille connue par la liste S3, l'upload ou l'explorateur)
  // et volumétrie de TEMP_DIR ; « insuffisant » désactive les boutons de
  // lancement. Le contrôle du serveur au pré-vol reste la vraie garde.
  const sources = selectedSources({ mode, selectedKey, selectedKeys, browseSelection, s3Objects, uploadedFile })
  const disk = useDiskStorage(sources)
  const diskBlocked = diskVerdict(disk, sources).status === 'insufficient'
  const listPollRef = useRef(null)                  // interval de polling global (lot)

  // Pré-remplir avec le fichier uploadé
  useEffect(() => {
    if (uploadedFile) {
      setSelectedKey(uploadedFile.s3Key)
      const baseName = stripDiskExtension(uploadedFile.fileName)
      setImageName(`${baseName}-migrated`)
    }
  }, [uploadedFile])

  // Charger les objets S3 et les flavors au montage
  useEffect(() => {
    loadS3Objects()
    loadFlavors()
    loadCapabilities()
  }, [])

  const loadCapabilities = () =>
    getCapabilities().then(res => setV2vCaps(res.data.virt_v2v)).catch(() => setV2vCaps(null))

  // Retrouver les tâches déjà connues du serveur : l'écran est démonté à chaque
  // changement d'étape, alors que les migrations continuent.
  useEffect(() => {
    let alive = true
    listTasks()
      .then(res => {
        const fetched = Array.isArray(res.data) ? res.data : []
        if (!alive || fetched.length === 0) return
        setTasks(prev => restoreTaskList(prev, fetched))
        if (hasActiveTask(fetched)) startListPolling()
      })
      .catch(err => console.error('Erreur lecture des tâches :', err))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Fermer tous les flux/timers au démontage du composant
  useEffect(() => {
    return () => {
      Object.values(eventSourcesRef.current).forEach(es => es.close())
      Object.values(pollTimersRef.current).forEach(id => clearInterval(id))
      if (listPollRef.current) clearInterval(listPollRef.current)
      eventSourcesRef.current = {}
      pollTimersRef.current = {}
      listPollRef.current = null
    }
  }, [])

  // Mettre à jour une tâche dans la liste
  const upsertTask = (data) =>
    setTasks(prev => prev.map(t => (t.task_id === data.task_id ? data : t)))

  // Arrêter le suivi (SSE + polling) d'une tâche
  const stopTracking = (taskId) => {
    const es = eventSourcesRef.current[taskId]
    if (es) { es.close(); delete eventSourcesRef.current[taskId] }
    const timer = pollTimersRef.current[taskId]
    if (timer) { clearInterval(timer); delete pollTimersRef.current[taskId] }
  }

  // Polling de secours si le flux SSE échoue (proxy, réseau…)
  const startPollingFallback = (taskId) => {
    if (pollTimersRef.current[taskId]) return
    pollTimersRef.current[taskId] = setInterval(async () => {
      try {
        const res = await getTaskStatus(taskId)
        upsertTask(res.data)
        if (TERMINAL.includes(res.data.status)) stopTracking(taskId)
      } catch { /* tâche éventuellement évincée : on laisse le timer suivant gérer */ }
    }, 2500)
  }

  // S'abonner à l'avancement d'une tâche via Server-Sent Events
  const subscribeTask = (taskId) => {
    if (eventSourcesRef.current[taskId] || pollTimersRef.current[taskId]) return
    if (typeof EventSource === 'undefined') {
      startPollingFallback(taskId)
      return
    }
    try {
      const es = new EventSource(taskEventsUrl(taskId))
      es.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data)
          upsertTask(data)
          if (TERMINAL.includes(data.status)) stopTracking(taskId)
        } catch { /* ignorer les lignes non-JSON (keep-alive) */ }
      }
      es.onerror = () => {
        // SSE indisponible → bascule en polling de secours
        es.close()
        delete eventSourcesRef.current[taskId]
        startPollingFallback(taskId)
      }
      eventSourcesRef.current[taskId] = es
    } catch {
      startPollingFallback(taskId)
    }
  }

  const loadS3Objects = async () => {
    try {
      const res = await listS3Objects()
      setS3Objects(res.data.objects || [])
    } catch {
      // S3 pas encore configuré, ignorer
    }
  }

  const loadFlavors = async () => {
    setFlavorsLoading(true)
    try {
      const res = await listFlavors()
      setFlavors(res.data || [])
    } catch {
      // OVH pas encore configuré, ignorer
    } finally {
      setFlavorsLoading(false)
    }
  }

  const handleFlavorSelect = (flavorId) => {
    const flavor = flavors.find(f => f.id === flavorId)
    if (flavor) {
      setSelectedFlavor(flavor)
      setMinDiskGb(flavor.disk_gb)
      setMinRamMb(flavor.ram_mb)
    } else {
      setSelectedFlavor(null)
    }
  }

  // ── Lancer la conversion ──────────────────
  const handleStartConversion = async () => {
    if (!selectedKey || !imageName || diskBlocked) return
    setLaunching(true)
    setLaunchErrors([])

    try {
      const res = await startConversion(selectedKey, imageName, minDiskGb, minRamMb, diskBus, osType, firmware, null, guestPreparation)
      setTasks(prev => [res.data, ...prev])
      // Suivre l'avancement en temps réel (SSE, fallback polling)
      subscribeTask(res.data.task_id)
    } catch (err) {
      console.error('Erreur lancement conversion :', err)
      setLaunchErrors([{ name: imageName, message: apiErrorMessage(err) }])
    } finally {
      setLaunching(false)
      disk.refresh() // l'espace réservé par la nouvelle tâche
    }
  }

  // ── Migration par lot ─────────────────────
  // Polling global de la liste : un seul flux pour N tâches (évite la limite
  // ~6 connexions SSE du navigateur lors d'un gros lot).
  const stopListPolling = () => {
    if (listPollRef.current) { clearInterval(listPollRef.current); listPollRef.current = null }
  }

  const startListPolling = () => {
    if (listPollRef.current) return
    listPollRef.current = setInterval(async () => {
      try {
        const res = await listTasks()
        // Décision d'arrêt prise sur les données reçues, de façon synchrone :
        // un calcul fait dans le callback de setTasks peut être différé par
        // React et arrêtait le suivi dès le premier tick (affichage figé).
        const { tasks: merged, anyActive } = mergeTaskList(tasksRef.current, res.data)
        tasksRef.current = merged
        setTasks(prev => mergeTaskList(prev, res.data).tasks)
        if (!anyActive) stopListPolling()
      } catch { /* transitoire : on réessaiera au tick suivant */ }
    }, 2500)
  }

  const toggleKey = (key) =>
    setSelectedKeys(prev =>
      prev.includes(key) ? prev.filter(k => k !== key) : [...prev, key])

  const allSelected = s3Objects.length > 0 && selectedKeys.length === s3Objects.length
  const toggleSelectAll = () =>
    setSelectedKeys(allSelected ? [] : s3Objects.map(o => o.key))

  /**
   * Lance une migration par image (options communes du lot) et suit le tout
   * via un unique polling de liste.
   * @param {Array<{key: string, bucket?: string}>} items
   * @returns {Promise<Array<{key: string, bucket?: string}>>} images refusées, à garder sélectionnées
   */
  const launchMany = async (items) => {
    const launched = []
    const refused = []
    const errors = []
    for (const item of items) {
      const { key, bucket } = item
      const name = `${stripDiskExtension(key)}${imageSuffix}`
      try {
        // Dimensionnement auto (min_disk_gb=0) : déduit de la taille virtuelle
        const res = await startConversion(key, name, 0, minRamMb, diskBus, osType, firmware, bucket || null, guestPreparation)
        launched.push(res.data)
      } catch (e) {
        console.error('Lot — échec du lancement pour', bucket || '', key, e)
        refused.push(item)
        errors.push({ name: key.split('/').pop(), message: apiErrorMessage(e) })
      }
    }
    if (launched.length) {
      setTasks(prev => [...launched, ...prev])
      startListPolling() // un seul flux de suivi pour tout le lot
    }
    setLaunchErrors(errors)
    return refused
  }

  const handleBatchConversion = async () => {
    if (selectedKeys.length === 0 || diskBlocked) return
    setLaunching(true)
    setLaunchErrors([])
    try {
      const refused = await launchMany(selectedKeys.map(key => ({ key })))
      setSelectedKeys(refused.map(item => item.key))
    } finally {
      setLaunching(false)
      disk.refresh()
    }
  }

  const handleBrowseConversion = async () => {
    if (browseSelection.length === 0 || diskBlocked) return
    setLaunching(true)
    setLaunchErrors([])
    try {
      setBrowseSelection(await launchMany(browseSelection))
    } finally {
      setLaunching(false)
      disk.refresh()
    }
  }

  // ── Synthèse globale des tâches (tableau de bord) ──
  const summary = useMemo(() => {
    const s = { total: tasks.length, active: 0, completed: 0, failed: 0, pending: 0 }
    let progressSum = 0
    for (const t of tasks) {
      progressSum += t.progress || 0
      if (t.status === 'completed') s.completed++
      else if (t.status === 'failed') s.failed++
      else if (t.status === 'pending') s.pending++
      else s.active++
    }
    s.avgProgress = tasks.length ? Math.round(progressSum / tasks.length) : 0
    return s
  }, [tasks])

  // ── Rendu d'une tâche individuelle ────────
  const TaskCard = ({ task }) => {
    const currentStepIdx = STEPS.findIndex(s => s.key === task.status)

    return (
      <div className="task-card card p-4 space-y-3 animate-fade-in">
        {/* En-tête */}
        <div className="task-head flex items-center justify-between">
          <div className="task-names flex items-center gap-2">
            <span className="text-xs font-mono text-gray-400">#{task.task_id}</span>
            <span className="task-name text-xs font-mono font-medium text-gray-700">{task.image_name}</span>
            {task.source_platform && PLATFORMS[task.source_platform] && (
              <span className={`task-platform px-1.5 py-0.5 rounded border text-[10px] font-semibold ${PLATFORMS[task.source_platform].cls}`}>
                {PLATFORMS[task.source_platform].label}
              </span>
            )}
            {task.bucket && (
              <span className="task-bucket text-[10px] font-mono text-gray-400 truncate max-w-[10rem]" title={`${task.bucket}/${task.s3_key}`}>
                {task.bucket}
              </span>
            )}
          </div>
          <span className={`task-state text-xs font-semibold ${statusColor(task.status)}`}>
            {task.status === 'completed' ? 'Terminé' :
             task.status === 'failed' ? 'Échec' :
             task.status === 'pending' ? 'En attente' : 'En cours'}
          </span>
        </div>

        {/* Étapes du pipeline */}
        <div className="task-steps flex items-center gap-1">
          {STEPS.map((step, idx) => {
            const Icon = step.icon
            const isActive = step.key === task.status
            const isDone = task.status === 'completed' || (currentStepIdx > idx)
            const isFailed = task.status === 'failed' && isActive

            return (
              <div key={step.key} className="task-stage flex items-center gap-1 flex-1">
                <div className={`task-step flex items-center gap-1.5 px-2 py-1.5 rounded-lg flex-1 text-xs
                  transition-all duration-300
                  ${isActive && !isFailed ? 'bg-accent-50 text-accent-600' :
                    isDone ? 'bg-brand-50 text-brand-600 tone-ok' :
                    isFailed ? 'bg-red-50 text-red-500' :
                    'bg-gray-50 text-gray-400'
                  }`}>
                  {isActive && !isFailed && !isDone ? (
                    <Loader2 className="w-3 h-3 animate-spin flex-shrink-0" />
                  ) : isDone ? (
                    <CheckCircle2 className="w-3 h-3 flex-shrink-0" />
                  ) : isFailed ? (
                    <XCircle className="w-3 h-3 flex-shrink-0" />
                  ) : (
                    <Icon className="w-3 h-3 flex-shrink-0" />
                  )}
                  <span className="truncate">{step.label}</span>
                </div>
                {idx < STEPS.length - 1 && (
                  <ArrowRight className="task-arrow w-3 h-3 text-gray-300 flex-shrink-0" />
                )}
              </div>
            )
          })}
        </div>

        {/* Barre de progression globale */}
        <div className="space-y-1">
          <div className="thin-bar h-1.5 bg-gray-100 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-700 ease-out
                ${task.status === 'completed' ? 'bg-brand-500 tone-ok' :
                  task.status === 'failed' ? 'bg-red-500' :
                  'bg-gradient-to-r from-accent-500 to-accent-400'}`}
              style={{ width: `${task.progress}%` }}
            />
          </div>
          <p className="task-message text-[11px] text-gray-400">{task.message}</p>
        </div>

        {/* Contrôles de compatibilité */}
        <CompatibilityPanel
          task={task}
          open={openChecks[task.task_id]}
          onToggle={(isOpen) => setOpenChecks(prev => ({ ...prev, [task.task_id]: isOpen }))}
        />

        {/* Résultat final */}
        {task.status === 'completed' && task.glance_image_id && (
          <div className="space-y-2">
            <div className="task-image tone-ok flex items-center gap-2 px-3 py-2 bg-brand-50 border border-brand-100
              rounded-lg text-xs text-brand-700">
              <Sparkles className="w-3.5 h-3.5" />
              <span>Image Glance : <span className="font-mono">{task.glance_image_id}</span></span>
            </div>
            <div className="task-foot flex items-center justify-between">
              {task.created_at && task.updated_at && (
                <span className="text-[11px] text-gray-400">
                  Durée : {formatDuration(
                    (new Date(task.updated_at) - new Date(task.created_at)) / 1000
                  )}
                </span>
              )}
              <a
                href={taskReportUrl(task.task_id)}
                target="_blank"
                rel="noopener noreferrer"
                className="task-report inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px]
                  font-medium bg-gray-50 border border-gray-200 text-gray-600
                  hover:bg-gray-100 hover:text-gray-800 transition-colors"
              >
                <FileText className="w-3.5 h-3.5" />
                Rapport de migration
              </a>
            </div>
          </div>
        )}

        {task.status === 'failed' && task.error && (
          <div className="conv-note px-3 py-2 bg-red-50 border border-red-100 rounded-lg text-xs text-red-500">
            {task.error}
          </div>
        )}
      </div>
    )
  }

  // ── Fiche Windows ─────────────────────────
  // Clé de la checklist : l'image visée (clé S3, sinon nom d'image) ; pour
  // un lot de plusieurs images, la liste triée des clés.
  const windowsTarget = (() => {
    const fileOf = (k) => k.split('/').pop()
    if (mode === 'single') {
      const key = selectedKey || imageName
      return { key, label: key ? fileOf(key) : 'Aucune image choisie' }
    }
    const keys = mode === 'batch'
      ? selectedKeys
      : browseSelection.map(i => (i.bucket ? `${i.bucket}/${i.key}` : i.key))
    if (keys.length === 0) return { key: '', label: 'Aucune image choisie' }
    if (keys.length === 1) return { key: keys[0], label: fileOf(keys[0]) }
    return { key: `lot:${[...keys].sort().join('|')}`, label: `Lot de ${keys.length} images` }
  })()

  /** Reporte les réglages recommandés par l'assistant dans le formulaire. */
  const applyWindowsSettings = ({ diskBus: bus, guestPreparation: prep, firmware: fw }) => {
    setDiskBus(bus)
    setGuestPreparation(prep)
    setFirmware(fw)
  }

  const windowsSheet = osType === 'windows' && (
    <WindowsSheet
      imageKey={windowsTarget.key}
      imageLabel={windowsTarget.label}
      osType={osType}
      diskBus={diskBus}
      firmware={firmware}
      guestPreparation={guestPreparation}
      caps={v2vCaps}
      onApply={applyWindowsSettings}
    />
  )

  // Options communes aux modes « lot » et « explorateur »
  const batchOptions = (
    <div className="conv-pair grid grid-cols-2 gap-3.5">
      <div className="space-y-1.5">
        <label className="field-label">Type d'OS</label>
        <select value={osType} onChange={(e) => setOsType(e.target.value)} className="input-field">
          <option value="linux">Linux</option>
          <option value="windows">Windows</option>
        </select>
      </div>
      <div className="space-y-1.5">
        <label className="field-label">Bus disque</label>
        <select value={diskBus} onChange={(e) => setDiskBus(e.target.value)} className="input-field">
          <option value="scsi">SCSI virtio (recommandé)</option>
          <option value="virtio">VirtIO block</option>
          <option value="ide">IDE — legacy</option>
        </select>
      </div>
      <div className="col-span-2">
        <FirmwareSelect value={firmware} onChange={setFirmware} />
      </div>
      <div className="col-span-2">
        <GuestPreparationSelect value={guestPreparation} onChange={setGuestPreparation}
          osType={osType} caps={v2vCaps} />
      </div>
      {windowsSheet}
      <div className="space-y-1.5">
        <label className="field-label">RAM min (Mo)</label>
        <input type="number" min={0} value={minRamMb}
          onChange={(e) => setMinRamMb(+e.target.value)} className="input-field" />
      </div>
      <div className="space-y-1.5">
        <label className="field-label">Suffixe du nom d'image</label>
        <input type="text" value={imageSuffix}
          onChange={(e) => setImageSuffix(e.target.value)} className="input-field font-mono" />
      </div>
    </div>
  )

  // Flavor compatible le plus petit (calculé une seule fois par rendu)
  const matchingFlavors = flavors.filter(f => f.disk_gb >= minDiskGb && f.ram_mb >= minRamMb)
  const bestFlavor = matchingFlavors.length > 0 ? matchingFlavors[0] : null

  // Explication sous un bouton de lancement désactivé faute d'espace.
  const diskBlockReason = diskBlocked && (
    <p id="disk-block-reason" className="conv-block text-[12px] text-red-800 text-center">
      Conversion désactivée : espace disque insuffisant pour cette migration (voir
      « Disque de conversion »).
    </p>
  )

  // Refus du serveur au lancement, sous le bouton concerné.
  const launchErrorBox = launchErrors.length > 0 && (
    <div role="alert" className="conv-note flex items-start gap-2 px-3.5 py-2.5 bg-red-50 border border-red-100
      rounded-xl text-xs text-red-800">
      <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-semibold">
          {launchErrors.length > 1 ? `${launchErrors.length} migrations non lancées` : 'Migration non lancée'}
        </p>
        <ul className="mt-0.5 space-y-0.5">
          {launchErrors.map((e, i) => (
            <li key={`${e.name}-${i}`} className="break-words">
              <span className="font-mono">{e.name}</span> : {e.message}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )

  return (
    <div className="conv space-y-4 animate-slide-up">
      {/* ── Disque de conversion (volumétrie de TEMP_DIR) ── */}
      <StorageCard disk={disk} sources={sources} caps={v2vCaps} onRefreshCaps={loadCapabilities} />

      {/* ── Formulaire de conversion ─────────── */}
      <div className="conv-form card p-6 space-y-4">
        <div>
          <p className="eyebrow mb-1">Étape 3</p>
          <h3 className="conv-title text-lg font-black tracking-tight text-gray-900 flex items-center gap-2.5">
            <span className="icon-badge w-9 h-9 bg-brand-50 border border-brand-200">
              <Cog className="w-5 h-5 text-brand-500" />
            </span>
            Convertir &amp; Importer
          </h3>
        </div>

        {/* Sélecteur de mode : unitaire / par lot */}
        <div className="seg flex gap-1 p-1 bg-gray-50 border border-gray-200 rounded-xl">
          {[
            { id: 'single', label: 'Migration unitaire', icon: File },
            { id: 'batch', label: 'Migration par lot', icon: Layers },
            { id: 'browse', label: 'Explorer les buckets', icon: FolderSearch },
          ].map(m => {
            const Icon = m.icon
            return (
              <button key={m.id} aria-pressed={mode === m.id}
                onClick={() => { setMode(m.id); setLaunchErrors([]) }}
                className={`flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-semibold transition-colors
                  ${mode === m.id ? 'bg-white text-brand-600 shadow-card' : 'text-gray-400 hover:text-gray-600'}`}>
                <Icon className="w-3.5 h-3.5" /> {m.label}
              </button>
            )
          })}
        </div>

        {mode === 'single' && (<>
        {/* Sélection du fichier S3 */}
        <div className="space-y-1.5">
          <label className="field-label">Source — .vmdk, .qcow2, .ova ou vzdump .vma (Object Storage)</label>
          <div className="flex gap-2">
            <input
              type="text"
              value={selectedKey}
              onChange={(e) => setSelectedKey(e.target.value)}
              placeholder="vmdk-uploads/mon-image.vmdk | .qcow2 | .ova | .vma.zst"
              className="input-field flex-1 font-mono"
            />
            <button onClick={loadS3Objects}
              className="conv-refresh px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl
                hover:bg-gray-100 hover:border-gray-300 transition-colors"
              title="Rafraîchir la liste S3">
              <RefreshCw className="w-4 h-4 text-gray-500" />
            </button>
          </div>
          {/* Liste déroulante des fichiers S3 */}
          {s3Objects.length > 0 && (
            <div className="src-chips flex flex-wrap gap-1.5 mt-1.5">
              {s3Objects.map(obj => (
                <button
                  key={obj.key}
                  onClick={() => setSelectedKey(obj.key)}
                  aria-pressed={selectedKey === obj.key}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-mono border transition-colors
                    ${selectedKey === obj.key
                      ? 'bg-brand-50 text-brand-600 border-brand-200'
                      : 'bg-gray-50 text-gray-500 border-gray-200 hover:text-gray-700 hover:border-gray-300'
                    }`}
                >
                  {obj.key.split('/').pop()}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Nom de l'image Glance */}
        <div className="space-y-1.5">
          <label className="field-label">Nom de l'image dans Glance</label>
          <input
            type="text"
            value={imageName}
            onChange={(e) => setImageName(e.target.value)}
            placeholder="mon-image-migrated"
            className="input-field"
          />
        </div>

        {/* Options : type d'OS + bus disque */}
        <div className="conv-pair grid grid-cols-2 gap-3.5">
          <div className="space-y-1.5">
            <label className="field-label">Type d'OS</label>
            <select value={osType} onChange={(e) => setOsType(e.target.value)} className="input-field">
              <option value="linux">Linux</option>
              <option value="windows">Windows</option>
            </select>
          </div>
          <div className="space-y-1.5">
            <label className="field-label">Bus disque</label>
            <select value={diskBus} onChange={(e) => setDiskBus(e.target.value)} className="input-field">
              <option value="scsi">SCSI virtio (recommandé OVH)</option>
              <option value="virtio">VirtIO block</option>
              <option value="ide">IDE — compatible legacy</option>
            </select>
          </div>
        </div>

        <FirmwareSelect value={firmware} onChange={setFirmware} />

        <GuestPreparationSelect value={guestPreparation} onChange={setGuestPreparation}
          osType={osType} caps={v2vCaps} />

        {/* Avertissement virtio-win pour Windows + VirtIO sans préparation virt-v2v */}
        {osType === 'windows' && diskBus !== 'ide'
          && guestPreparationOutcome(guestPreparation, osType, v2vCaps) !== 'yes' && (
          <div className="conv-note flex items-start gap-2 px-3.5 py-2.5 bg-amber-50 border border-amber-100
            rounded-xl text-xs text-amber-700">
            <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0 text-amber-500" />
            <div>
              <p className="font-semibold">Pilotes virtio-win requis</p>
              <p className="text-amber-600 mt-0.5">
                Windows sur bus VirtIO (virtio-scsi / virtio-blk) nécessite les pilotes
                <span className="font-mono"> virtio-win</span> installés dans le guest.
                Sans ces pilotes, la VM ne détectera pas le disque au boot.
              </p>
            </div>
          </div>
        )}

        {/* Fiche Windows (checklist et assistant) */}
        {windowsSheet}

        {/* Sélecteur de flavor OVHcloud */}
        <div className="space-y-1.5">
          <label className="field-label">Flavor OVHcloud cible</label>
          <select
            value={selectedFlavor?.id || ''}
            onChange={(e) => handleFlavorSelect(e.target.value)}
            className="input-field">
            <option value="">Personnalisé (saisie manuelle)</option>
            {flavors.map(f => (
              <option key={f.id} value={f.id}>
                {f.name} — {f.vcpus} vCPU, {f.ram_mb} Mo RAM, {f.disk_gb} Go disque
              </option>
            ))}
          </select>
          {flavorsLoading && (
            <p className="conv-hint text-[11px] text-gray-400 flex items-center gap-1">
              <Loader2 className="w-3 h-3 animate-spin" /> Chargement des flavors...
            </p>
          )}
        </div>

        {/* Indicateur du flavor compatible le plus petit */}
        {!selectedFlavor && minDiskGb > 0 && flavors.length > 0 && (
          bestFlavor ? (
            <div className="conv-note conv-note-info flex items-center gap-2 px-3.5 py-2.5 bg-accent-50 border border-accent-100
              rounded-xl text-xs text-accent-600">
              <Monitor className="w-3.5 h-3.5 flex-shrink-0" />
              <span>
                Flavor compatible le plus petit :
                <span className="font-mono font-semibold ml-1">{bestFlavor.name}</span>
                {' '}({bestFlavor.disk_gb} Go, {bestFlavor.ram_mb} Mo RAM, {bestFlavor.vcpus} vCPU)
              </span>
            </div>
          ) : (
            <div className="conv-note flex items-center gap-2 px-3.5 py-2.5 bg-red-50 border border-red-100
              rounded-xl text-xs text-red-500">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
              <span>Aucun flavor OVH ne correspond à {minDiskGb} Go / {minRamMb} Mo</span>
            </div>
          )
        )}

        {/* Estimation indicative du coût mensuel */}
        {(() => {
          const costFlavor = selectedFlavor || bestFlavor
          const cost = estimateMonthlyCost(costFlavor)
          if (!cost) return null
          return (
            <div className="conv-note flex items-start gap-2 px-3.5 py-2.5 bg-gray-50 border border-gray-200
              rounded-xl text-xs text-gray-600">
              <Wallet className="w-3.5 h-3.5 mt-0.5 flex-shrink-0 text-gray-400" />
              <span>
                Coût mensuel estimé pour <span className="font-mono font-semibold">{costFlavor.name}</span> :
                <span className="font-semibold text-gray-800 ml-1">{formatEUR(cost.total)}/mois</span>
                <span className="text-gray-400"> — estimation indicative, hors remises ; à valider sur votre grille OVHcloud.</span>
              </span>
            </div>
          )
        })()}

        {/* Disque cible + RAM min */}
        <div className="conv-pair grid grid-cols-2 gap-3.5">
          <div className="space-y-1.5">
            <label className="field-label">Disque cible (Go)</label>
            <input type="number" value={minDiskGb}
              onChange={(e) => { setMinDiskGb(+e.target.value); setSelectedFlavor(null) }}
              min={0} placeholder="50" className="input-field" />
          </div>
          <div className="space-y-1.5">
            <label className="field-label">RAM min (Mo)</label>
            <input type="number" value={minRamMb}
              onChange={(e) => { setMinRamMb(+e.target.value); setSelectedFlavor(null) }}
              min={0} className="input-field" />
          </div>
        </div>

        {/* Bouton de lancement */}
        <button
          onClick={handleStartConversion}
          disabled={launching || !selectedKey || !imageName || diskBlocked}
          aria-describedby={diskBlocked ? 'disk-block-reason' : undefined}
          className="btn-cta w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
            bg-brand-500 text-white shadow-card
            hover:bg-brand-600 hover:shadow-card-hover active:scale-[0.99]
            disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <span className="flex items-center justify-center gap-2">
            {launching ? (
              <><Loader2 className="w-4 h-4 animate-spin" /> Lancement…</>
            ) : (
              <><Play className="w-4 h-4" /> Convertir &amp; Importer vers OVH</>
            )}
          </span>
        </button>
        {diskBlockReason}
        {launchErrorBox}

        {/* Info métadonnées OVH */}
        <div className="conv-props space-y-1 pt-1">
          <p className="text-[11px] text-gray-400 text-center leading-relaxed">
            Propriétés Glance :
            <span className="font-mono"> hw_disk_bus={diskBus}</span>
            {diskBus === 'scsi' && <> · <span className="font-mono">hw_scsi_model=virtio-scsi</span></>}
            {' '}· <span className="font-mono">hw_vif_model=virtio</span>
            {' '}· <span className="font-mono">os_type={osType}</span>
            {' '}· <span className="font-mono">hw_qemu_guest_agent=yes</span>
            {' '}· <span className="font-mono">disk_format=qcow2</span>
            {firmware === 'uefi' && <> · <span className="font-mono">hw_firmware_type=uefi</span> · <span className="font-mono">hw_machine_type=q35</span></>}
            {firmware === 'auto' && <> · <span className="font-mono">firmware détecté (BIOS/UEFI)</span></>}
          </p>
          <p className="text-[11px] text-amber-600 text-center">
            "Disque cible" réduit la taille virtuelle au flavor OVH voulu, uniquement si
            toutes les partitions y tiennent (contrôle automatique) — sinon la taille d'origine est conservée.
          </p>
        </div>
        </>)}

        {/* ── Mode par lot ─────────────────────── */}
        {mode === 'batch' && (<>
          {/* Sélection multiple de fichiers */}
          <div className="space-y-1.5">
            <div className="pick-head flex items-center justify-between">
              <label className="field-label">
                Images disque à migrer ({selectedKeys.length} sélectionné{selectedKeys.length > 1 ? 's' : ''})
              </label>
              <div className="flex items-center gap-2">
                <button onClick={toggleSelectAll} className="pick-all text-[11px] text-brand-600 hover:underline">
                  {allSelected ? 'Tout désélectionner' : 'Tout sélectionner'}
                </button>
                <button onClick={loadS3Objects} title="Rafraîchir la liste S3"
                  className="conv-refresh p-1 rounded hover:bg-gray-100">
                  <RefreshCw className="w-3.5 h-3.5 text-gray-400" />
                </button>
              </div>
            </div>
            {s3Objects.length === 0 ? (
              <p className="conv-hint text-xs text-gray-400">Aucune image (.vmdk, .qcow2, .ova, vzdump) trouvée dans le bucket.</p>
            ) : (
              <div className="pick-list max-h-56 overflow-auto rounded-xl border border-gray-200 divide-y divide-gray-100">
                {s3Objects.map(obj => {
                  const checked = selectedKeys.includes(obj.key)
                  return (
                    <label key={obj.key}
                      className={`pick-row flex items-center gap-2.5 px-3 py-2 cursor-pointer text-xs
                        ${checked ? 'bg-brand-50/50' : 'hover:bg-gray-50'}`}>
                      <input type="checkbox" checked={checked}
                        onChange={() => toggleKey(obj.key)} className="accent-brand-500" />
                      <File className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
                      <span className="font-mono text-gray-700 truncate flex-1">{obj.key.split('/').pop()}</span>
                      <span className="text-gray-400">{(obj.size / (1024 ** 3)).toFixed(1)} Go</span>
                    </label>
                  )
                })}
              </div>
            )}
          </div>

          {batchOptions}

          <p className="conv-hint text-[11px] text-gray-400">
            Dimensionnement automatique : la taille virtuelle de chaque image est déduite du disque source.
            La concurrence est gérée côté serveur — les migrations au-delà du quota restent « en attente ».
          </p>

          <button onClick={handleBatchConversion}
            disabled={launching || selectedKeys.length === 0 || diskBlocked}
            aria-describedby={diskBlocked ? 'disk-block-reason' : undefined}
            className="btn-cta w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
              bg-brand-500 text-white shadow-card hover:bg-brand-600 hover:shadow-card-hover
              active:scale-[0.99] disabled:opacity-40 disabled:cursor-not-allowed">
            <span className="flex items-center justify-center gap-2">
              {launching ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> Lancement…</>
              ) : (
                <><Layers className="w-4 h-4" /> Lancer {selectedKeys.length || ''} migration{selectedKeys.length > 1 ? 's' : ''}</>
              )}
            </span>
          </button>
          {diskBlockReason}
          {launchErrorBox}
        </>)}

        {/* ── Mode explorateur de buckets ──── */}
        {mode === 'browse' && (<>
          <p className="conv-hint text-[11px] text-gray-400">
            Parcourez les buckets de votre compte Object Storage pour trouver des images
            {' '}<span className="font-semibold text-sky-700">VMware</span> (.vmdk, archives .ova) ou
            {' '}<span className="font-semibold text-orange-700">Proxmox</span> / KVM (.qcow2, sauvegardes vzdump),
            pré-vérifiez-les puis migrez la sélection vers OVHcloud Public Cloud.
          </p>
          <BucketBrowser selected={browseSelection} onChange={setBrowseSelection} />
          {batchOptions}
          <button onClick={handleBrowseConversion}
            disabled={launching || browseSelection.length === 0 || diskBlocked}
            aria-describedby={diskBlocked ? 'disk-block-reason' : undefined}
            className="btn-cta w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
              bg-brand-500 text-white shadow-card hover:bg-brand-600 hover:shadow-card-hover
              active:scale-[0.99] disabled:opacity-40 disabled:cursor-not-allowed">
            <span className="flex items-center justify-center gap-2">
              {launching ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> Lancement…</>
              ) : (
                <><FolderSearch className="w-4 h-4" /> Migrer {browseSelection.length || ''} image{browseSelection.length > 1 ? 's' : ''} vers OVHcloud</>
              )}
            </span>
          </button>
          {diskBlockReason}
          {launchErrorBox}
        </>)}
      </div>

      {/* ── Tableau de bord global ───────────── */}
      {tasks.length > 0 && (
        <div className="dash card p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="conv-title text-sm font-bold text-gray-900 flex items-center gap-2">
              <ListChecks className="w-4 h-4 text-brand-500" /> Tableau de bord ({summary.total})
            </h3>
            <span className="dash-total text-xs text-gray-400">{summary.avgProgress}% global</span>
          </div>
          <div className="thin-bar h-1.5 bg-gray-100 rounded-full overflow-hidden">
            <div className="h-full bg-brand-500 rounded-full transition-all duration-500"
              style={{ width: `${summary.avgProgress}%` }} />
          </div>
          <div className="dash-counts grid grid-cols-4 gap-2 text-center">
            {[
              { label: 'En attente', val: summary.pending, cls: 'text-gray-500' },
              { label: 'En cours', val: summary.active, cls: 'text-accent-600' },
              { label: 'Terminées', val: summary.completed, cls: 'text-brand-600 tone-ok' },
              { label: 'Erreurs', val: summary.failed, cls: 'text-red-500' },
            ].map(s => (
              <div key={s.label} data-empty={s.val === 0} className="rounded-lg bg-gray-50 border border-gray-100 py-2">
                <div className={`text-lg font-bold ${s.cls}`}>{s.val}</div>
                <div className="text-[10px] text-gray-400 uppercase tracking-wide">{s.label}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Liste des tâches ─────────────────── */}
      {tasks.length > 0 && (
        <div className="task-list space-y-3">
          <h3 className="conv-title text-xs font-semibold text-gray-500 uppercase tracking-wider px-1">
            Tâches de conversion ({tasks.length})
          </h3>
          {tasks.map(task => (
            <TaskCard key={task.task_id} task={task} />
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * Sélecteur de la préparation de l'invité (virt-v2v) avec l'état des
 * dépendances du serveur et l'effet attendu pour l'OS choisi.
 */
function GuestPreparationSelect({ value, onChange, osType, caps }) {
  const outcome = guestPreparationOutcome(value, osType, caps)
  const missing = osType === 'windows' ? missingWindowsTools(caps) : caps?.available ? [] : ['virt-v2v']
  const hint = {
    yes: { cls: 'text-brand-600 tone-ok', text: `virt-v2v ${caps?.version || ''} injectera les pilotes VirtIO et adaptera l'OS à KVM.` },
    no: { cls: 'text-gray-400', text: osType === 'windows' && value === 'auto' && missing.length
      ? `Non disponible sur ce serveur (manquant : ${missing.join(', ')}) — import sans préparation.`
      : 'Aucune modification du système invité.' },
    unavailable: { cls: 'text-red-500', text: `Impossible sur ce serveur (manquant : ${missing.join(', ')}).` },
  }[outcome]
  return (
    <div className="space-y-1.5">
      <label className="field-label">Préparation de l'invité</label>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="input-field">
        <option value="auto">Automatique — virt-v2v pour Windows (recommandé)</option>
        <option value="virt-v2v">Toujours virt-v2v (Windows et Linux)</option>
        <option value="none">Aucune (disque importé tel quel)</option>
      </select>
      <p className={`conv-hint text-[11px] ${hint.cls}`}>{hint.text}{caps && !caps.kvm && outcome === 'yes' ? ' (sans KVM : plus lent)' : ''}</p>
    </div>
  )
}

/** Sélecteur du firmware de démarrage (propriété Glance hw_firmware_type). */
function FirmwareSelect({ value, onChange }) {
  return (
    <div className="space-y-1.5">
      <label className="field-label">Firmware de démarrage</label>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="input-field">
        <option value="auto">Automatique — détecté via la table de partitions (recommandé)</option>
        <option value="bios">BIOS (legacy)</option>
        <option value="uefi">UEFI (hw_firmware_type=uefi, machine q35)</option>
      </select>
    </div>
  )
}

/**
 * Détail des contrôles de compatibilité d'une tâche (format, intégrité,
 * démarrage, dimensionnement), triés du plus grave au moins grave.
 */
function CompatibilityPanel({ task, open, onToggle }) {
  const report = task.compatibility
  if (!report || !report.checks?.length) return null
  const { sorted, counts } = summarizeChecks(report)
  const archive = report.archive
  const facts = [
    archive && `Archive ${FORMAT_LABELS[archive.format] || archive.format}${archive.vm_name ? ` « ${archive.vm_name} »` : ''}`,
    archive?.boot_disk && `disque ${archive.boot_disk}`,
    archive?.guest_os && `OS ${archive.guest_os}`,
    archive?.cpus && archive?.memory_mb && `${archive.cpus} vCPU / ${archive.memory_mb} Mo`,
    report.source_format && `Source ${(FORMAT_LABELS[report.source_format] || report.source_format)}`,
    report.vmdk_create_type,
    report.vmdk_adapter_type && `contrôleur ${report.vmdk_adapter_type}`,
    report.qcow2_version && `QCOW2 v${report.qcow2_version}`,
    report.partition_table && `table ${report.partition_table.toUpperCase()}`,
    task.firmware && task.firmware !== 'auto' && `firmware ${task.firmware.toUpperCase()}`,
    task.guest_preparation === 'virt-v2v' && 'préparé par virt-v2v',
  ].filter(Boolean)

  return (
    <details className="task-checks group rounded-lg border border-gray-100 bg-gray-50/60"
      open={open ?? counts.error > 0}
      onToggle={(e) => { if (e.currentTarget.open !== (open ?? counts.error > 0)) onToggle(e.currentTarget.open) }}>
      <summary className="flex items-center gap-2 px-3 py-2 cursor-pointer text-xs text-gray-600 select-none">
        <ShieldCheck className="w-3.5 h-3.5 text-brand-500" />
        <span className="font-semibold">Contrôles de compatibilité</span>
        <span className="task-check-counts ml-auto flex gap-1.5">
          {['error', 'warning', 'ok'].filter(l => counts[l]).map(l => (
            <span key={l} data-level={l} className={`px-1.5 py-0.5 rounded border text-[10px] ${CHECK_LEVELS[l].cls}`}>
              {counts[l]} {CHECK_LEVELS[l].label}
            </span>
          ))}
        </span>
      </summary>
      <div className="px-3 pb-3 space-y-1.5">
        {facts.length > 0 && (
          <p className="conv-hint text-[11px] text-gray-400 font-mono">{facts.join(' · ')}</p>
        )}
        <ul className="task-check-list space-y-1">
          {sorted.map((check, idx) => (
            <li key={`${check.code}-${idx}`} data-level={check.level}
              className={`px-2 py-1.5 rounded border text-[11px] leading-snug ${CHECK_LEVELS[check.level]?.cls || ''}`}>
              <span className="font-semibold mr-1">{CHECK_LEVELS[check.level]?.label}</span>
              {check.message}
            </li>
          ))}
        </ul>
      </div>
    </details>
  )
}

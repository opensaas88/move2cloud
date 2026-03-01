/**
 * TaskMonitor — Suivi en temps réel des tâches de conversion.
 *
 * Utilise un polling toutes les 2 secondes pour récupérer l'état
 * des tâches depuis le backend. Affiche une barre de progression
 * avec les étapes du pipeline (Download → Convert → Upload Glance).
 */

import { useState, useEffect, useRef } from 'react'
import {
  Play, RefreshCw, CheckCircle2, XCircle, Clock,
  Download, Cog, CloudUpload, Loader2, ArrowRight, Sparkles,
  AlertTriangle, Monitor
} from 'lucide-react'
import { startConversion, getTaskStatus, listS3Objects, listFlavors } from '../api/client'

// Mapping des statuts vers les étapes visuelles
const STEPS = [
  { key: 'downloading',      label: 'Téléchargement OVH',  icon: Download },
  { key: 'converting',       label: 'Conversion QCOW2',   icon: Cog },
  { key: 'uploading_glance', label: 'Import Glance',      icon: CloudUpload },
]

/** Couleur de fond selon le statut */
function statusColor(status) {
  switch (status) {
    case 'completed': return 'text-emerald-400'
    case 'failed':    return 'text-red-400'
    case 'pending':   return 'text-gray-500'
    default:          return 'text-accent-400'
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
  const [flavors, setFlavors] = useState([])
  const [selectedFlavor, setSelectedFlavor] = useState(null)
  const [flavorsLoading, setFlavorsLoading] = useState(false)
  const [launching, setLaunching] = useState(false)
  const [tasks, setTasks] = useState([]) // Liste des tâches actives
  const pollingRef = useRef(null)

  // Pré-remplir avec le fichier uploadé
  useEffect(() => {
    if (uploadedFile) {
      setSelectedKey(uploadedFile.s3Key)
      // Générer un nom d'image par défaut
      const baseName = uploadedFile.fileName.replace(/\.vmdk$/i, '')
      setImageName(`${baseName}-migrated`)
    }
  }, [uploadedFile])

  // Charger les objets S3 et les flavors au montage
  useEffect(() => {
    loadS3Objects()
    loadFlavors()
  }, [])

  // Polling des tâches actives
  useEffect(() => {
    const activeTasks = tasks.filter(t =>
      !['completed', 'failed'].includes(t.status)
    )

    if (activeTasks.length > 0 && !pollingRef.current) {
      pollingRef.current = setInterval(async () => {
        const updatedTasks = await Promise.all(
          tasks.map(async (task) => {
            if (['completed', 'failed'].includes(task.status)) return task
            try {
              const res = await getTaskStatus(task.task_id)
              return res.data
            } catch {
              return task
            }
          })
        )
        setTasks(updatedTasks)

        // Arrêter le polling si toutes les tâches sont terminées
        const stillActive = updatedTasks.some(t =>
          !['completed', 'failed'].includes(t.status)
        )
        if (!stillActive && pollingRef.current) {
          clearInterval(pollingRef.current)
          pollingRef.current = null
        }
      }, 2000)
    }

    return () => {
      if (pollingRef.current) {
        clearInterval(pollingRef.current)
        pollingRef.current = null
      }
    }
  }, [tasks])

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
    if (!selectedKey || !imageName) return
    setLaunching(true)

    try {
      const res = await startConversion(selectedKey, imageName, minDiskGb, minRamMb, diskBus, osType)
      setTasks(prev => [res.data, ...prev])
    } catch (err) {
      console.error('Erreur lancement conversion :', err)
    } finally {
      setLaunching(false)
    }
  }

  // ── Rendu d'une tâche individuelle ────────
  const TaskCard = ({ task }) => {
    const currentStepIdx = STEPS.findIndex(s => s.key === task.status)

    return (
      <div className="bg-surface-900/40 border border-white/[0.04] rounded-xl p-4 space-y-3 animate-fade-in">
        {/* En-tête */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-xs font-mono text-gray-500">#{task.task_id}</span>
            <span className="text-xs font-mono text-gray-400">{task.image_name}</span>
          </div>
          <span className={`text-xs font-medium ${statusColor(task.status)}`}>
            {task.status === 'completed' ? 'Terminé' :
             task.status === 'failed' ? 'Échec' :
             task.status === 'pending' ? 'En attente' : 'En cours'}
          </span>
        </div>

        {/* Étapes du pipeline */}
        <div className="flex items-center gap-1">
          {STEPS.map((step, idx) => {
            const Icon = step.icon
            const isActive = step.key === task.status
            const isDone = task.status === 'completed' || (currentStepIdx > idx)
            const isFailed = task.status === 'failed' && isActive

            return (
              <div key={step.key} className="flex items-center gap-1 flex-1">
                <div className={`flex items-center gap-1.5 px-2 py-1.5 rounded-lg flex-1 text-xs
                  transition-all duration-300
                  ${isActive && !isFailed ? 'bg-accent-500/10 text-accent-400' :
                    isDone ? 'bg-emerald-500/10 text-emerald-400' :
                    isFailed ? 'bg-red-500/10 text-red-400' :
                    'bg-white/[0.02] text-gray-600'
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
                  <ArrowRight className="w-3 h-3 text-gray-700 flex-shrink-0" />
                )}
              </div>
            )
          })}
        </div>

        {/* Barre de progression globale */}
        <div className="space-y-1">
          <div className="h-1 bg-surface-900 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-700 ease-out
                ${task.status === 'completed' ? 'bg-emerald-500' :
                  task.status === 'failed' ? 'bg-red-500' :
                  'bg-gradient-to-r from-accent-600 to-accent-400'}`}
              style={{ width: `${task.progress}%` }}
            />
          </div>
          <p className="text-[11px] text-gray-500">{task.message}</p>
        </div>

        {/* Résultat final */}
        {task.status === 'completed' && task.glance_image_id && (
          <div className="flex items-center gap-2 px-3 py-2 bg-emerald-400/5 border border-emerald-400/10
            rounded-lg text-xs text-emerald-400">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Image Glance : <span className="font-mono">{task.glance_image_id}</span></span>
          </div>
        )}

        {task.status === 'failed' && task.error && (
          <div className="px-3 py-2 bg-red-400/5 border border-red-400/10 rounded-lg text-xs text-red-400">
            {task.error}
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-4 animate-slide-up">
      {/* ── Formulaire de conversion ─────────── */}
      <div className="bg-surface-900/40 border border-white/[0.04] rounded-xl p-5 space-y-4">
        <h3 className="text-sm font-semibold text-gray-200 flex items-center gap-2">
          <Cog className="w-4 h-4 text-accent-400" />
          Convertir & Importer
        </h3>

        {/* Sélection du fichier S3 */}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
            Fichier VMDK source (Object Storage)
          </label>
          <div className="flex gap-2">
            <input
              type="text"
              value={selectedKey}
              onChange={(e) => setSelectedKey(e.target.value)}
              placeholder="vmdk-uploads/mon-image.vmdk"
              className="flex-1 px-3 py-2.5 bg-surface-900/80 border border-white/[0.06] rounded-lg
                text-sm font-mono text-gray-200 placeholder-gray-600
                hover:border-white/10 focus:border-accent-500/40 transition-all"
            />
            <button onClick={loadS3Objects}
              className="px-3 py-2.5 bg-white/[0.03] border border-white/[0.06] rounded-lg
                hover:bg-white/[0.06] transition-colors"
              title="Rafraîchir la liste S3">
              <RefreshCw className="w-4 h-4 text-gray-400" />
            </button>
          </div>
          {/* Liste déroulante des fichiers S3 */}
          {s3Objects.length > 0 && (
            <div className="flex flex-wrap gap-1.5 mt-1.5">
              {s3Objects.map(obj => (
                <button
                  key={obj.key}
                  onClick={() => setSelectedKey(obj.key)}
                  className={`px-2 py-1 rounded text-[11px] font-mono transition-colors
                    ${selectedKey === obj.key
                      ? 'bg-accent-500/15 text-accent-400 border border-accent-500/20'
                      : 'bg-white/[0.03] text-gray-500 border border-white/[0.04] hover:text-gray-300'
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
          <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
            Nom de l'image dans Glance
          </label>
          <input
            type="text"
            value={imageName}
            onChange={(e) => setImageName(e.target.value)}
            placeholder="mon-image-migrated"
            className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06] rounded-lg
              text-sm text-gray-200 placeholder-gray-600
              hover:border-white/10 focus:border-accent-500/40 transition-all"
          />
        </div>

        {/* Options : type d'OS + bus disque */}
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
              Type d'OS
            </label>
            <select value={osType} onChange={(e) => setOsType(e.target.value)}
              className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06]
              rounded-lg text-sm text-gray-200 hover:border-white/10 focus:border-accent-500/40 transition-all">
              <option value="linux">Linux</option>
              <option value="windows">Windows</option>
            </select>
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
              Bus disque
            </label>
            <select value={diskBus} onChange={(e) => setDiskBus(e.target.value)}
              className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06]
              rounded-lg text-sm text-gray-200 hover:border-white/10 focus:border-accent-500/40 transition-all">
              <option value="scsi">SCSI virtio (recommandé OVH)</option>
              <option value="ide">IDE — compatible legacy</option>
            </select>
          </div>
        </div>

        {/* Avertissement virtio-win pour Windows + SCSI */}
        {osType === 'windows' && diskBus === 'scsi' && (
          <div className="flex items-start gap-2 px-3 py-2.5 bg-amber-400/5 border border-amber-400/10
            rounded-lg text-xs text-amber-400">
            <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0" />
            <div>
              <p className="font-medium">Pilotes virtio-win requis</p>
              <p className="text-amber-400/70 mt-0.5">
                Windows en mode SCSI+virtio-scsi nécessite les pilotes
                <span className="font-mono"> virtio-win</span> installés dans le guest.
                Sans ces pilotes, la VM ne détectera pas le disque au boot.
              </p>
            </div>
          </div>
        )}

        {/* Sélecteur de flavor OVHcloud */}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
            Flavor OVHcloud cible
          </label>
          <select
            value={selectedFlavor?.id || ''}
            onChange={(e) => handleFlavorSelect(e.target.value)}
            className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06]
            rounded-lg text-sm text-gray-200 hover:border-white/10 focus:border-accent-500/40 transition-all">
            <option value="">Personnalisé (saisie manuelle)</option>
            {flavors.map(f => (
              <option key={f.id} value={f.id}>
                {f.name} — {f.vcpus} vCPU, {f.ram_mb} Mo RAM, {f.disk_gb} Go disque
              </option>
            ))}
          </select>
          {flavorsLoading && (
            <p className="text-[11px] text-gray-600 flex items-center gap-1">
              <Loader2 className="w-3 h-3 animate-spin" /> Chargement des flavors...
            </p>
          )}
        </div>

        {/* Indicateur du flavor compatible le plus petit */}
        {!selectedFlavor && minDiskGb > 0 && flavors.length > 0 && (() => {
          const matching = flavors.filter(f => f.disk_gb >= minDiskGb && f.ram_mb >= minRamMb)
          const best = matching.length > 0 ? matching[0] : null
          return best ? (
            <div className="flex items-center gap-2 px-3 py-2 bg-accent-500/5 border border-accent-500/10
              rounded-lg text-xs text-accent-400">
              <Monitor className="w-3.5 h-3.5 flex-shrink-0" />
              <span>
                Flavor compatible le plus petit :
                <span className="font-mono font-medium ml-1">{best.name}</span>
                {' '}({best.disk_gb} Go, {best.ram_mb} Mo RAM, {best.vcpus} vCPU)
              </span>
            </div>
          ) : (
            <div className="flex items-center gap-2 px-3 py-2 bg-red-400/5 border border-red-400/10
              rounded-lg text-xs text-red-400">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
              <span>Aucun flavor OVH ne correspond à {minDiskGb} Go / {minRamMb} Mo</span>
            </div>
          )
        })()}

        {/* Disque cible + RAM min */}
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
              Disque cible (Go)
            </label>
            <input type="number" value={minDiskGb} onChange={(e) => { setMinDiskGb(+e.target.value); setSelectedFlavor(null) }}
              min={0} placeholder="50"
              className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06]
              rounded-lg text-sm text-gray-200 hover:border-white/10 focus:border-accent-500/40 transition-all" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-gray-400 uppercase tracking-wider">
              RAM min (Mo)
            </label>
            <input type="number" value={minRamMb} onChange={(e) => { setMinRamMb(+e.target.value); setSelectedFlavor(null) }}
              min={0} className="w-full px-3 py-2.5 bg-surface-900/80 border border-white/[0.06]
              rounded-lg text-sm text-gray-200 hover:border-white/10 focus:border-accent-500/40 transition-all" />
          </div>
        </div>

        {/* Bouton de lancement */}
        <button
          onClick={handleStartConversion}
          disabled={launching || !selectedKey || !imageName}
          className="btn-glow w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
            bg-gradient-to-r from-ovh to-ovh-light text-white
            hover:shadow-lg hover:shadow-ovh/20 active:scale-[0.99]
            disabled:opacity-30 disabled:cursor-not-allowed"
        >
          <span className="flex items-center justify-center gap-2">
            {launching ? (
              <><Loader2 className="w-4 h-4 animate-spin" /> Lancement…</>
            ) : (
              <><Play className="w-4 h-4" /> Convertir &amp; Importer vers OVH</>
            )}
          </span>
        </button>

        {/* Info métadonnées OVH */}
        <div className="space-y-1">
          <p className="text-[11px] text-gray-600 text-center">
            Propriétés Glance :
            <span className="font-mono"> hw_disk_bus={diskBus}</span>
            {diskBus === 'scsi' && <> · <span className="font-mono">hw_scsi_model=virtio-scsi</span></>}
            {' '}· <span className="font-mono">hw_vif_model=virtio</span>
            {' '}· <span className="font-mono">os_type={osType}</span>
            {' '}· <span className="font-mono">hw_qemu_guest_agent=yes</span>
            {' '}· <span className="font-mono">disk_format=qcow2</span>
          </p>
          <p className="text-[11px] text-amber-500/70 text-center">
            "Disque cible" réduit la taille virtuelle au flavor OVH voulu.
            Les données réelles de la VM doivent tenir dans cette taille.
          </p>
        </div>
      </div>

      {/* ── Liste des tâches ─────────────────── */}
      {tasks.length > 0 && (
        <div className="space-y-3">
          <h3 className="text-xs font-medium text-gray-500 uppercase tracking-wider px-1">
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

/**
 * TaskMonitor — Suivi en temps réel des tâches de conversion.
 *
 * Utilise un polling toutes les 2 secondes pour récupérer l'état
 * des tâches depuis le backend. Affiche une barre de progression
 * avec les étapes du pipeline (Download → Convert → Upload Glance).
 */

import { useState, useEffect, useRef } from 'react'
import {
  Play, RefreshCw, CheckCircle2, XCircle,
  Download, Cog, CloudUpload, Loader2, ArrowRight, Sparkles,
  AlertTriangle, Monitor
} from 'lucide-react'
import { startConversion, getTaskStatus, listS3Objects, listFlavors } from '../api/client'

// Mapping des statuts vers les étapes visuelles
const STEPS = [
  { key: 'downloading',      label: 'Téléchargement OVH', icon: Download },
  { key: 'converting',       label: 'Conversion QCOW2',   icon: Cog },
  { key: 'uploading_glance', label: 'Import Glance',      icon: CloudUpload },
]

/** Couleur de texte selon le statut */
function statusColor(status) {
  switch (status) {
    case 'completed': return 'text-brand-600'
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
      <div className="card p-4 space-y-3 animate-fade-in">
        {/* En-tête */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-xs font-mono text-gray-400">#{task.task_id}</span>
            <span className="text-xs font-mono font-medium text-gray-700">{task.image_name}</span>
          </div>
          <span className={`text-xs font-semibold ${statusColor(task.status)}`}>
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
                  ${isActive && !isFailed ? 'bg-accent-50 text-accent-600' :
                    isDone ? 'bg-brand-50 text-brand-600' :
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
                  <ArrowRight className="w-3 h-3 text-gray-300 flex-shrink-0" />
                )}
              </div>
            )
          })}
        </div>

        {/* Barre de progression globale */}
        <div className="space-y-1">
          <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-700 ease-out
                ${task.status === 'completed' ? 'bg-brand-500' :
                  task.status === 'failed' ? 'bg-red-500' :
                  'bg-gradient-to-r from-accent-500 to-accent-400'}`}
              style={{ width: `${task.progress}%` }}
            />
          </div>
          <p className="text-[11px] text-gray-400">{task.message}</p>
        </div>

        {/* Résultat final */}
        {task.status === 'completed' && task.glance_image_id && (
          <div className="flex items-center gap-2 px-3 py-2 bg-brand-50 border border-brand-100
            rounded-lg text-xs text-brand-700">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Image Glance : <span className="font-mono">{task.glance_image_id}</span></span>
          </div>
        )}

        {task.status === 'failed' && task.error && (
          <div className="px-3 py-2 bg-red-50 border border-red-100 rounded-lg text-xs text-red-500">
            {task.error}
          </div>
        )}
      </div>
    )
  }

  // Flavor compatible le plus petit (calculé une seule fois par rendu)
  const matchingFlavors = flavors.filter(f => f.disk_gb >= minDiskGb && f.ram_mb >= minRamMb)
  const bestFlavor = matchingFlavors.length > 0 ? matchingFlavors[0] : null

  return (
    <div className="space-y-4 animate-slide-up">
      {/* ── Formulaire de conversion ─────────── */}
      <div className="card p-6 space-y-4">
        <h3 className="text-base font-bold text-gray-900 flex items-center gap-2.5">
          <span className="icon-badge w-9 h-9 bg-brand-50 border border-brand-100">
            <Cog className="w-5 h-5 text-brand-500" />
          </span>
          Convertir &amp; Importer
        </h3>

        {/* Sélection du fichier S3 */}
        <div className="space-y-1.5">
          <label className="field-label">Fichier VMDK source (Object Storage)</label>
          <div className="flex gap-2">
            <input
              type="text"
              value={selectedKey}
              onChange={(e) => setSelectedKey(e.target.value)}
              placeholder="vmdk-uploads/mon-image.vmdk"
              className="input-field flex-1 font-mono"
            />
            <button onClick={loadS3Objects}
              className="px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl
                hover:bg-gray-100 hover:border-gray-300 transition-colors"
              title="Rafraîchir la liste S3">
              <RefreshCw className="w-4 h-4 text-gray-500" />
            </button>
          </div>
          {/* Liste déroulante des fichiers S3 */}
          {s3Objects.length > 0 && (
            <div className="flex flex-wrap gap-1.5 mt-1.5">
              {s3Objects.map(obj => (
                <button
                  key={obj.key}
                  onClick={() => setSelectedKey(obj.key)}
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
        <div className="grid grid-cols-2 gap-3.5">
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
              <option value="ide">IDE — compatible legacy</option>
            </select>
          </div>
        </div>

        {/* Avertissement virtio-win pour Windows + SCSI */}
        {osType === 'windows' && diskBus === 'scsi' && (
          <div className="flex items-start gap-2 px-3.5 py-2.5 bg-amber-50 border border-amber-100
            rounded-xl text-xs text-amber-700">
            <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0 text-amber-500" />
            <div>
              <p className="font-semibold">Pilotes virtio-win requis</p>
              <p className="text-amber-600 mt-0.5">
                Windows en mode SCSI+virtio-scsi nécessite les pilotes
                <span className="font-mono"> virtio-win</span> installés dans le guest.
                Sans ces pilotes, la VM ne détectera pas le disque au boot.
              </p>
            </div>
          </div>
        )}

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
            <p className="text-[11px] text-gray-400 flex items-center gap-1">
              <Loader2 className="w-3 h-3 animate-spin" /> Chargement des flavors...
            </p>
          )}
        </div>

        {/* Indicateur du flavor compatible le plus petit */}
        {!selectedFlavor && minDiskGb > 0 && flavors.length > 0 && (
          bestFlavor ? (
            <div className="flex items-center gap-2 px-3.5 py-2.5 bg-accent-50 border border-accent-100
              rounded-xl text-xs text-accent-600">
              <Monitor className="w-3.5 h-3.5 flex-shrink-0" />
              <span>
                Flavor compatible le plus petit :
                <span className="font-mono font-semibold ml-1">{bestFlavor.name}</span>
                {' '}({bestFlavor.disk_gb} Go, {bestFlavor.ram_mb} Mo RAM, {bestFlavor.vcpus} vCPU)
              </span>
            </div>
          ) : (
            <div className="flex items-center gap-2 px-3.5 py-2.5 bg-red-50 border border-red-100
              rounded-xl text-xs text-red-500">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
              <span>Aucun flavor OVH ne correspond à {minDiskGb} Go / {minRamMb} Mo</span>
            </div>
          )
        )}

        {/* Disque cible + RAM min */}
        <div className="grid grid-cols-2 gap-3.5">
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
          disabled={launching || !selectedKey || !imageName}
          className="w-full py-3 rounded-xl text-sm font-semibold transition-all duration-200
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

        {/* Info métadonnées OVH */}
        <div className="space-y-1 pt-1">
          <p className="text-[11px] text-gray-400 text-center leading-relaxed">
            Propriétés Glance :
            <span className="font-mono"> hw_disk_bus={diskBus}</span>
            {diskBus === 'scsi' && <> · <span className="font-mono">hw_scsi_model=virtio-scsi</span></>}
            {' '}· <span className="font-mono">hw_vif_model=virtio</span>
            {' '}· <span className="font-mono">os_type={osType}</span>
            {' '}· <span className="font-mono">hw_qemu_guest_agent=yes</span>
            {' '}· <span className="font-mono">disk_format=qcow2</span>
          </p>
          <p className="text-[11px] text-amber-600 text-center">
            "Disque cible" réduit la taille virtuelle au flavor OVH voulu.
            Les données réelles de la VM doivent tenir dans cette taille.
          </p>
        </div>
      </div>

      {/* ── Liste des tâches ─────────────────── */}
      {tasks.length > 0 && (
        <div className="space-y-3">
          <h3 className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-1">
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

/**
 * Données et logique pure de la fiche et de l'assistant « VM Windows ».
 *
 * Les textes viennent de la maquette validée
 * (audit/80-mockups/cloud-migration/assistant-windows.html). Dans les
 * textes, un passage entre accents graves (`ainsi`) est affiché en <code>.
 *
 * Rien ici ne touche au DOM : les fonctions sont testées sans navigateur,
 * et le composant WindowsAssistant (chargé à la demande) ne fait que les
 * afficher.
 */

import { guestPreparationOutcome } from './disk'

/** Les trois étapes de l'assistant, dans l'ordre. */
export const WINDOWS_STEPS = [
  {
    id: 'avant-export',
    title: "Avant l'export",
    hint: 'Sur la VM VMware',
    intro: "À faire sur la VM **avant** d'exporter les disques. Les points marqués « bloquant » empêchent le démarrage s'ils sont oubliés.",
    items: [
      {
        id: 'arret-complet', blocking: true,
        title: 'Arrêt complet, sans veille prolongée',
        text: 'Désactivez le démarrage rapide (`powercfg /h off`), puis arrêtez la VM. Un disque « hiberné » ne peut pas être modifié par virt-v2v.',
      },
      {
        id: 'bitlocker-suspendu', blocking: true,
        title: 'BitLocker suspendu ou désactivé',
        text: "Un volume chiffré n'est pas lisible pendant la conversion : `manage-bde -protectors -disable C:`. À réactiver après la migration.",
      },
      {
        id: 'reseau-note',
        title: 'Configuration réseau notée',
        text: 'La carte réseau change (VMXNET3 devient VirtIO) : une IP fixe est perdue. Notez IP, masque, passerelle et DNS.',
      },
      {
        id: 'admin-local',
        title: 'Compte administrateur local connu',
        text: 'Indispensable pour se connecter par la console OpenStack si le réseau ne remonte pas, ou si le domaine est injoignable.',
      },
      {
        id: 'snapshots',
        title: 'Snapshots consolidés',
        text: "Exportez un disque sans chaîne de snapshots (consolidation dans vSphere), sinon l'état exporté peut être ancien.",
      },
      {
        id: 'vmware-tools',
        title: 'VMware Tools',
        text: 'La préparation virt-v2v tente de les retirer au premier démarrage. Sans préparation, désinstallez-les avant l\'export.',
      },
    ],
  },
  {
    id: 'reglages',
    title: 'Réglages',
    hint: 'Conversion et image',
    intro: 'Réglages recommandés pour Windows, et ce que le serveur peut appliquer. « Appliquer » reporte ces valeurs dans le formulaire.',
    items: [],
  },
  {
    id: 'premier-demarrage',
    title: 'Premier démarrage',
    hint: 'Dans OpenStack',
    intro: "Après la création de l'instance depuis l'image. Le premier démarrage est plus long : Windows installe les pilotes et peut redémarrer une ou deux fois.",
    items: [
      {
        id: 'console',
        title: 'Suivre le démarrage dans la console',
        text: "Ouvrez la console de l'instance (Horizon ou `openstack console url show`) et attendez l'écran de connexion.",
      },
      {
        id: 'reseau-reconfigure',
        title: 'Réseau reconfiguré',
        text: "Si l'IP était fixe, reprenez les valeurs notées sur la nouvelle carte « Red Hat VirtIO Ethernet ». En DHCP, rien à faire.",
      },
      {
        id: 'activation',
        title: 'Activation Windows vérifiée',
        text: 'Le changement de matériel peut demander une réactivation : `slmgr /dlv` pour l\'état, selon votre licence (KMS, SPLA du fournisseur, clé propre).',
      },
      {
        id: 'bitlocker-reactive',
        title: 'BitLocker réactivé',
        text: "`manage-bde -protectors -enable C:`, si vous l'aviez suspendu.",
      },
      {
        id: 'heure-domaine',
        title: 'Heure et domaine',
        text: "Vérifiez l'heure (synchronisation NTP ou contrôleur de domaine) et la relation d'approbation avec le domaine.",
      },
    ],
  },
]

/** Identifiants de toutes les cases, dans l'ordre d'affichage. */
export const CHECKLIST_IDS = WINDOWS_STEPS.flatMap(s => s.items.map(i => i.id))

/** Préfixe des clés localStorage (une entrée par image). */
export const STORAGE_PREFIX = 'cmt.windows-checklist.v1:'

/** Clé utilisée quand aucune image n'est encore choisie. */
export const NO_IMAGE_KEY = '(sans image)'

/**
 * Clé de stockage d'une image.
 * @param {string} imageKey clé S3 ou nom de l'image
 * @returns {string}
 */
export function storageKey(imageKey) {
  return STORAGE_PREFIX + (imageKey || NO_IMAGE_KEY)
}

/**
 * Lit les cases cochées d'une image. Un localStorage indisponible
 * (navigation privée, quota, valeur corrompue) donne une liste vide.
 * @param {string} imageKey
 * @returns {string[]} identifiants cochés, limités à ceux qui existent
 */
export function loadChecked(imageKey) {
  try {
    const raw = window.localStorage.getItem(storageKey(imageKey))
    const ids = JSON.parse(raw || '[]')
    return Array.isArray(ids) ? ids.filter(id => CHECKLIST_IDS.includes(id)) : []
  } catch {
    return []
  }
}

/**
 * Enregistre les cases cochées d'une image ; une erreur d'écriture est
 * ignorée (la progression reste alors en mémoire pour la session).
 * @param {string} imageKey
 * @param {string[]} ids
 */
export function saveChecked(imageKey, ids) {
  try {
    window.localStorage.setItem(storageKey(imageKey), JSON.stringify(ids))
  } catch {
    /* stockage indisponible : rien à faire */
  }
}

/**
 * Peut-on préparer un Windows (pilotes VirtIO injectés) sur ce serveur ?
 * Le backend exige virt-v2v, virtio-win ET rhsrvany.exe (windows_ready).
 */
export function canPrepareWindows(caps) {
  return guestPreparationOutcome('auto', 'windows', caps) === 'yes'
}

/**
 * Réglages recommandés pour une VM Windows.
 *
 * SCSI virtio n'est sûr que si virt-v2v peut injecter les pilotes dans
 * Windows : sinon le disque est invisible au démarrage (écran bleu
 * INACCESSIBLE_BOOT_DEVICE) et le repli est IDE.
 *
 * @param {object|null} caps capacités virt-v2v (GET /conversion/capabilities)
 * @returns {{diskBus: string, guestPreparation: string, firmware: string}}
 */
export function recommendedSettings(caps) {
  return {
    diskBus: canPrepareWindows(caps) ? 'scsi' : 'ide',
    guestPreparation: 'auto',
    firmware: 'auto',
  }
}

const BUS_LABELS = { scsi: 'SCSI virtio', virtio: 'VirtIO block', ide: 'IDE' }
const FIRMWARE_LABELS = { auto: 'détection automatique', bios: 'BIOS', uefi: 'UEFI' }

/**
 * Puces de la fiche, calculées à partir de l'état réel du formulaire.
 * @param {{osType: string, diskBus: string, firmware: string, guestPreparation: string, caps: object|null}} s
 * @param {string[]} checked cases cochées (pour le rappel « IP fixe »)
 * @returns {Array<{label: string, level: 'ok'|'warn'}>}
 */
export function windowsChips({ osType, diskBus, firmware, guestPreparation, caps }, checked = []) {
  const prepared = guestPreparationOutcome(guestPreparation, osType, caps) === 'yes'
  const chips = []
  if (diskBus === 'ide') {
    chips.push({ label: 'Bus IDE (repli, plus lent)', level: 'warn' })
  } else {
    chips.push({ label: `Bus ${BUS_LABELS[diskBus] || diskBus}`, level: prepared ? 'ok' : 'warn' })
  }
  chips.push(prepared
    ? { label: 'Pilotes VirtIO (virt-v2v)', level: 'ok' }
    : { label: 'Sans préparation virt-v2v', level: 'warn' })
  chips.push({ label: `Firmware : ${FIRMWARE_LABELS[firmware] || firmware}`, level: 'ok' })
  if (!checked.includes('reseau-reconfigure')) {
    chips.push({ label: 'IP fixe à reprendre', level: 'warn' })
  }
  return chips
}

/**
 * Lignes du tableau « Réglages » de l'assistant.
 * @returns {Array<{key: string, label: string, value: string, status: string, warn: boolean}>}
 */
export function settingsRows({ osType, diskBus, firmware, guestPreparation, caps }) {
  const outcome = guestPreparationOutcome(guestPreparation, osType, caps)
  const prepared = outcome === 'yes'
  const known = !!caps
  const rows = []

  rows.push(osType === 'windows'
    ? { key: 'os', label: "Type d'OS", value: "Windows — propriétés d'image `os_type=windows` (horloge locale)", status: 'appliqué', warn: false }
    : { key: 'os', label: "Type d'OS", value: 'Linux — choisissez Windows dans le formulaire', status: 'à vérifier', warn: true })

  if (diskBus === 'ide') {
    rows.push({ key: 'bus', label: 'Bus disque', value: 'IDE — démarre sans pilotes VirtIO, mais plus lent', status: 'repli', warn: true })
  } else if (prepared) {
    rows.push({ key: 'bus', label: 'Bus disque', value: `${BUS_LABELS[diskBus]}, avec les pilotes injectés par virt-v2v`, status: 'appliqué', warn: false })
  } else {
    rows.push({ key: 'bus', label: 'Bus disque', value: `${BUS_LABELS[diskBus]} sans pilotes injectés : Windows ne trouvera pas son disque`, status: 'à vérifier', warn: true })
  }

  if (prepared) {
    rows.push({ key: 'prep', label: "Préparation de l'invité", value: `virt-v2v${caps?.version ? ' ' + caps.version : ''} : pilotes VirtIO (disque, réseau), agent invité`, status: 'appliqué', warn: false })
  } else if (guestPreparation === 'none') {
    rows.push({ key: 'prep', label: "Préparation de l'invité", value: 'Aucune : le disque est importé tel quel', status: 'désactivée', warn: true })
  } else {
    rows.push({ key: 'prep', label: "Préparation de l'invité", value: known ? 'virt-v2v ne peut pas préparer Windows sur ce serveur' : 'Capacités du serveur inconnues', status: 'indisponible', warn: true })
  }

  rows.push(firmware === 'auto'
    ? { key: 'firmware', label: 'Firmware', value: 'Automatique — détecté sur la table de partitions (GPT → UEFI, MBR → BIOS)', status: 'appliqué', warn: false }
    : { key: 'firmware', label: 'Firmware', value: `Forcé : ${FIRMWARE_LABELS[firmware] || firmware}`, status: 'choisi', warn: false })

  if (!known) {
    rows.push({ key: 'virtio-win', label: 'Pilotes virtio-win', value: 'Capacités du serveur inconnues', status: 'à vérifier', warn: true })
    rows.push({ key: 'firstboot', label: 'Scripts 1er démarrage', value: 'Capacités du serveur inconnues', status: 'à vérifier', warn: true })
  } else {
    rows.push(caps.virtio_win
      ? { key: 'virtio-win', label: 'Pilotes virtio-win', value: 'ISO présente sur le serveur (`VIRTIO_WIN`)', status: 'disponible', warn: false }
      : { key: 'virtio-win', label: 'Pilotes virtio-win', value: 'Absents du serveur (`VIRTIO_WIN`) : pas de pilotes à injecter', status: 'absent', warn: true })
    rows.push(caps.firstboot_tool
      ? { key: 'firstboot', label: 'Scripts 1er démarrage', value: '`rhsrvany.exe` présent : scripts de premier démarrage installés', status: 'disponible', warn: false }
      : { key: 'firstboot', label: 'Scripts 1er démarrage', value: '`rhsrvany.exe` absent : virt-v2v ne peut pas préparer Windows', status: 'à vérifier', warn: true })
  }
  return rows
}

/**
 * Découpe un texte en segments, les passages entre accents graves étant
 * du code et ceux entre ** de l'emphase.
 * @example segments('a `b` **c**') // [{t:'a '}, {t:'b', code:true}, {t:' '}, {t:'c', strong:true}]
 */
export function segments(text) {
  const out = []
  const re = /`([^`]+)`|\*\*([^*]+)\*\*/g
  let last = 0
  let m
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ t: text.slice(last, m.index) })
    out.push(m[1] !== undefined ? { t: m[1], code: true } : { t: m[2], strong: true })
    last = re.lastIndex
  }
  if (last < text.length) out.push({ t: text.slice(last) })
  return out
}

/** Échappe un texte pour l'insérer dans du HTML. */
export function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}

/**
 * Page HTML autonome et imprimable de la checklist (fenêtre dédiée).
 * Tout texte variable (nom d'image) est échappé.
 * @param {string} imageLabel
 * @param {string[]} checked
 * @param {Array} rows lignes de settingsRows()
 * @returns {string}
 */
export function printableHtml(imageLabel, checked, rows) {
  const fmt = (text) => segments(text).map(s =>
    s.code ? `<code>${escapeHtml(s.t)}</code>` : s.strong ? `<b>${escapeHtml(s.t)}</b>` : escapeHtml(s.t)).join('')
  const steps = WINDOWS_STEPS.map((step, i) => {
    const body = step.items.length
      ? `<ul>${step.items.map(it => `<li><span class="box">${checked.includes(it.id) ? '☑' : '☐'}</span><div><b>${escapeHtml(it.title)}</b>${it.blocking ? ' <span class="tag">bloquant</span>' : ''}<br>${fmt(it.text)}</div></li>`).join('')}</ul>`
      : `<table>${rows.map(r => `<tr><th>${escapeHtml(r.label)}</th><td>${fmt(r.value)}</td><td class="${r.warn ? 'w' : 's'}">${escapeHtml(r.status)}</td></tr>`).join('')}</table>`
    return `<section><h2>${i + 1}. ${escapeHtml(step.title)} <small>${escapeHtml(step.hint)}</small></h2><p>${fmt(step.intro)}</p>${body}</section>`
  }).join('')
  return `<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Fiche Windows — ${escapeHtml(imageLabel)}</title>
<style>
body{font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#0f172a;font-size:12.5px;line-height:1.5;margin:24px}
h1{font-size:20px;font-weight:900;margin:0}h1+p{color:#5b6472;margin:2px 0 14px}
h2{font-size:14px;font-weight:900;color:#065f46;border-bottom:2px solid #bbf7d0;padding-bottom:3px;margin:16px 0 6px}h2 small{color:#5b6472;font-weight:600}
ul{list-style:none;padding:0;margin:0}li{display:flex;gap:8px;padding:5px 0;border-bottom:1px solid #e6e9ee;break-inside:avoid}
.box{font-size:15px;line-height:1}.tag{font-size:10px;font-weight:800;text-transform:uppercase;color:#b45309}
code{font-family:ui-monospace,Menlo,monospace;font-size:11px;background:#f1f5f9;border:1px solid #e6e9ee;border-radius:4px;padding:0 4px}
table{border-collapse:collapse;width:100%}th,td{border:1px solid #e6e9ee;padding:5px 8px;text-align:left;vertical-align:top}th{color:#5b6472;background:#f9fafb;width:28%}
td.s{color:#047857;font-weight:800;white-space:nowrap}td.w{color:#b45309;font-weight:800;white-space:nowrap}
@media print{body{margin:0}@page{margin:14mm}}
</style></head><body><h1>Migration d'une VM Windows</h1><p>${escapeHtml(imageLabel)} · ${checked.length} / ${CHECKLIST_IDS.length} points cochés</p>${steps}</body></html>`
}

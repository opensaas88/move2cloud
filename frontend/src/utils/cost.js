/**
 * Estimation INDICATIVE du coût mensuel d'un flavor OVHcloud.
 *
 * ⚠️ Les tarifs ci-dessous sont des ordres de grandeur paramétrables : ajustez-les
 * selon votre contrat OVHcloud / vos remises MSP. L'objectif est de donner une
 * visibilité budgétaire au client, pas un devis exact.
 */

// Tarifs mensuels indicatifs (€). À ajuster selon votre grille OVHcloud.
export const RATES = {
  perVcpu: 3.0,      // € / vCPU / mois
  perGbRam: 2.0,     // € / Go de RAM / mois
  perGbDisk: 0.04,   // € / Go de disque / mois
}

/**
 * Estime le coût mensuel d'un flavor.
 * @param {{vcpus:number, ram_mb:number, disk_gb:number}} flavor
 * @returns {{total:number, breakdown:object}|null}
 */
export function estimateMonthlyCost(flavor) {
  if (!flavor) return null
  const ramGb = (flavor.ram_mb || 0) / 1024
  const cpu = (flavor.vcpus || 0) * RATES.perVcpu
  const ram = ramGb * RATES.perGbRam
  const disk = (flavor.disk_gb || 0) * RATES.perGbDisk
  return { total: cpu + ram + disk, breakdown: { cpu, ram, disk } }
}

/** Formate un montant en euros (ex. "42,50 €"). */
export function formatEUR(amount) {
  if (amount == null || !isFinite(amount)) return '—'
  return new Intl.NumberFormat('fr-FR', {
    style: 'currency', currency: 'EUR', maximumFractionDigits: 0,
  }).format(amount)
}

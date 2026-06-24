/**
 * SovereigntyBanner — bandeau de réassurance « souveraineté des données ».
 *
 * Rappelle où résident les données (région OVHcloud, France/UE) et que le
 * transfert ne passe par aucun cloud tiers. Argument clé pour les ETI.
 */

import { ShieldCheck } from 'lucide-react'
import { getConfiguredRegion, regionLocation } from '../utils/sovereignty'

export default function SovereigntyBanner() {
  const region = getConfiguredRegion()
  const { city, country, flag } = regionLocation(region)
  const place = city ? `${city} (${country})` : country

  return (
    <div className="flex items-start gap-2.5 px-4 py-2.5 rounded-xl border
      bg-brand-50/70 border-brand-100 text-brand-700 text-xs leading-relaxed">
      <ShieldCheck className="w-4 h-4 mt-0.5 flex-shrink-0 text-brand-500" />
      <p>
        <span className="font-semibold">{flag} Données souveraines</span>
        {' — '}hébergées sur <span className="font-semibold">OVHcloud {region.toUpperCase()} · {place}</span>.
        Transfert direct navigateur → Object Storage, <span className="font-medium">sans cloud tiers</span>.
        Conforme RGPD (données dans l'UE).
      </p>
    </div>
  )
}

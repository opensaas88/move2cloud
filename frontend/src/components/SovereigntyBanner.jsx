/**
 * SovereigntyBanner — bandeau de réassurance « souveraineté des données ».
 *
 * Rappelle où résident les données (région OVHcloud, France/UE) et que le
 * transfert ne passe par aucun cloud tiers. Argument clé pour les ETI.
 *
 * Présenté comme la section marine de la page /offre/ de PBSaaS. Le contenu
 * reste dynamique : la région vient de la configuration enregistrée.
 */

import { ShieldCheck } from 'lucide-react'
import { getConfiguredRegion, regionLocation } from '../utils/sovereignty'

export default function SovereigntyBanner() {
  const region = getConfiguredRegion()
  const { city, country, flag } = regionLocation(region)
  const place = city ? `${city} (${country})` : country

  return (
    <section aria-label="Souveraineté des données"
      className="flex flex-wrap sm:flex-nowrap items-center gap-3 sm:gap-4 bg-navy text-white rounded-2xl px-5 py-4">
      <ShieldCheck className="w-5 h-5 flex-shrink-0 text-brand-400" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="text-[11px] font-extrabold uppercase tracking-[0.1em] text-brand-400">
          {flag} Données souveraines
        </p>
        <p className="text-[13px] leading-relaxed text-white/75">
          Hébergées sur <span className="font-semibold text-white">OVHcloud {region.toUpperCase()} · {place}</span>.
          Transfert direct navigateur → Object Storage, <span className="font-semibold text-white">sans cloud tiers</span>.
          Conforme RGPD (données dans l'UE).
        </p>
      </div>
      <span className="text-xs font-bold text-brand-400 rounded-full px-3 py-1 whitespace-nowrap border"
        style={{ borderColor: 'rgba(52,211,153,.35)' }}>
        Souverain
      </span>
    </section>
  )
}

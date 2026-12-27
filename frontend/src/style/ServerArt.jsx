import { useId } from 'react'

/**
 * Un serveur vu de face, image principale du style Lumière.
 *
 * Reprise de dell-stack (`components/server-art.tsx`). Décorative, donc masquée
 * aux lecteurs d'écran. Ses couleurs `--art-*` n'existent qu'en Lumière : à
 * poser dans un bloc `only-lumiere`.
 */
export function ServerArt({ units = 1, off = false }) {
  const id = useId()
  const H = units === 1 ? 84 : 172
  const led = off ? "var(--art-off)" : "var(--art-led)"
  const cells = units === 1
    ? Array.from({ length: 10 }, (_, i) => ({ x: 44 + i * 81.4, y: 9, w: 77.4, h: 66 }))
    : Array.from({ length: 12 }, (_, i) => ({ x: 44 + (i % 4) * 203.5, y: 9 + Math.floor(i / 4) * 52, w: 199.5, h: 48 }))
  return (
    <svg className="server-art" viewBox={`0 0 900 ${H}`} style={{ display: "block", width: "100%", height: "auto", opacity: off ? 0.38 : 1 }} aria-hidden focusable="false">
      <defs>
        <linearGradient id={`${id}a`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="var(--art-1)" /><stop offset=".5" stopColor="var(--art-2)" /><stop offset="1" stopColor="var(--art-3)" />
        </linearGradient>
        <linearGradient id={`${id}b`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="var(--art-bay-1)" /><stop offset="1" stopColor="var(--art-bay-2)" />
        </linearGradient>
        <pattern id={`${id}p`} width="8" height="8" patternUnits="userSpaceOnUse"><circle cx="4" cy="4" r="2.1" fill="var(--art-hole)" /></pattern>
      </defs>
      <rect x=".75" y=".75" width="898.5" height={H - 1.5} rx="9" fill={`url(#${id}a)`} stroke="var(--art-line)" strokeWidth="1.5" />
      <path d="M10 2.5H890" stroke="var(--art-light)" strokeWidth="1.5" />
      <circle cx="22" cy="24" r="4.5" fill={led} />
      <rect x="16" y="38" width="12" height={H - 54} rx="4" fill="var(--art-3)" stroke="var(--art-line)" />
      <circle cx="878" cy="24" r="7" fill="none" stroke="var(--art-mark)" strokeWidth="2" />
      <path d="M878 14v9" stroke="var(--art-mark)" strokeWidth="2" />
      <rect x="871" y="42" width="14" height="5" rx="1.5" fill="var(--art-hole)" />
      <rect x="871" y="54" width="14" height="5" rx="1.5" fill="var(--art-hole)" />
      {cells.map((c) => (
        <g key={`${c.x}-${c.y}`}>
          <rect x={c.x} y={c.y} width={c.w} height={c.h} rx="5" fill={`url(#${id}b)`} stroke="var(--art-line)" />
          <rect x={c.x + 7} y={c.y + 7} width={c.w - 14} height={c.h - 26} fill={`url(#${id}p)`} />
          <rect x={c.x + 7} y={c.y + c.h - 14} width={c.w - 28} height="7" rx="3.5" fill="var(--art-mark)" opacity=".55" />
          <circle cx={c.x + c.w - 11} cy={c.y + c.h - 10.5} r="2.6" fill={led} />
        </g>
      ))}
    </svg>
  )
}

/** Une pile de serveurs ; au-delà de quatre, la pile cesse de grandir. */
export function ServerStack({ count = 1, units = 1, down = 0 }) {
  const n = Math.min(4, Math.max(1, count))
  return (
    <div className="server-stack">
      {Array.from({ length: n }, (_, i) => <ServerArt key={i} units={units} off={i >= n - down} />)}
    </div>
  )
}

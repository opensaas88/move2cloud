/**
 * La France en points et les datacenters d'OVHcloud où l'application envoie les
 * images ; un trait relie les serveurs, à gauche, à la région choisie.
 *
 * Décorative, donc à poser dans un bloc `only-lumiere` masqué aux lecteurs
 * d'écran : le bandeau de souveraineté dit la même chose en texte.
 *
 * Contour : Natural Earth 1:10m (domaine public), projection conique conforme
 * (parallèles 44 et 49, méridien 3° E), dans un cadre de 460 × 440. Chaque ligne
 * donne des paires « premier point, nombre de points ».
 */
const ROWS = [
  [], [18, 2], [18, 4], [17, 5], [18, 6], [17, 7, 25, 1], [15, 11], [8, 2, 13, 14], [9, 2, 14, 17],
  [9, 23], [9, 26], [0, 5, 9, 25], [1, 33], [1, 33], [2, 32], [3, 30], [6, 28], [6, 26], [7, 25],
  [7, 24], [8, 23], [8, 22], [9, 21, 31, 1], [9, 20, 30, 2], [10, 23], [9, 23], [11, 22], [9, 24],
  [9, 23], [9, 23], [9, 24], [9, 23], [9, 24], [8, 27], [9, 26], [8, 25], [7, 17, 26, 7],
  [8, 14, 28, 4], [10, 12, 40, 1], [12, 2, 15, 6, 39, 1], [18, 4, 39, 2], [19, 1, 38, 3], [39, 2],
  [38, 2], [39, 2],
]
const STEP = 11

/** Un point est un trait de longueur nulle à bouts ronds : un seul tracé pour toute la carte. */
const DOTS = ROWS.map((row, r) => {
  let d = ''
  for (let i = 0; i < row.length; i += 2) {
    const x = 5 + (row[i] + (r % 2) / 2) * STEP
    d += `M${x} ${(5 + r * STEP * 0.866).toFixed(1)}h0${`m${STEP} 0h0`.repeat(row[i + 1] - 1)}`
  }
  return d
}).join('')

/** Position des régions, dans la même projection ; codes de `OVH_S3_REGIONS`. */
export const SITES = {
  rbx: { name: 'Roubaix', x: 241.6, y: 24.6 },
  sbg: { name: 'Strasbourg', x: 376.8, y: 114.8 },
  'eu-west-par': { name: 'Paris', x: 217.4, y: 106.4 },
  gra: { name: 'Gravelines', x: 212, y: 11.1, left: true },
}

/** @param {{region?: string}} props Code S3 de la région choisie. */
export default function FranceMap({ region }) {
  const target = SITES[region]
  return (
    <svg className="france-map" viewBox="-30 -14 560 468" aria-hidden="true" focusable="false">
      <path className="map-dots" d={DOTS} />
      {/* Le trait commence hors du cadre, au bord des serveurs. */}
      {target && (
        <g className="map-flow">
          <path d={`M-140 222C-20 222 ${target.x - 70} ${target.y + 150} ${target.x - 3} ${target.y + 15}`} />
          <circle cx="-140" cy="222" r="5" />
        </g>
      )}
      {Object.entries(SITES).map(([code, { name, x, y, left }]) => {
        const on = code === region
        const gap = on ? 22 : 18
        return (
          <g key={code} className={`map-site${on ? ' is-selected' : ''}`}>
            {on && <circle className="map-halo" cx={x} cy={y} r="17" />}
            <circle className="map-point" cx={x} cy={y} r={on ? 9 : 7} />
            <text x={left ? x - gap : x + gap} y={y} dy=".35em" textAnchor={left ? 'end' : 'start'}>{name}</text>
          </g>
        )
      })}
    </svg>
  )
}

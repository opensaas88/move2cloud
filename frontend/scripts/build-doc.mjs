/**
 * Fabrique `docs/index.html`, la documentation publiée par GitHub Pages.
 *
 *   npm run doc        (depuis frontend/)
 *
 * Deux sources, à modifier à la place du HTML :
 *   - `docs/installation.md` : installation du serveur ;
 *   - `src/guide/guide-utilisateur.md` : guide affiché dans l'application.
 * Les captures viennent de `docs/captures/`. `src/guide/doc.test.js` échoue si la
 * page n'a pas été refaite après une modification.
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { renderGuide } from '../src/guide/renderGuide.js'

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), '..')
export const DOCS = join(FRONTEND, '..', 'docs')
const REPO = 'https://github.com/opensaas88/move2cloud'

/** Captures du guide remplacées par celles de la documentation. */
const GUIDE_IMAGES = {
  './images/etape-1-configuration.png': 'captures/configuration.webp',
  './images/etape-2-upload.png': 'captures/upload.webp',
  './images/etape-3-conversion.png': 'captures/conversion.webp',
}

/** Captures ajoutées sous un titre : ancre → [fichier, description, étroite]. */
const FIGURES = {
  'se-connecter': ['connexion', 'Écran de connexion : bouton GitHub et formulaire identifiant et mot de passe'],
  'vérifier-lespace-disponible': ['disque-et-pilotes', 'Carte « Disque de conversion » : 248 Go libres, assez d’espace, pilotes Windows installés', true],
  'suivre-une-migration': ['suivi', 'Tableau de bord et quatre tâches : en cours, en attente, terminée et en échec'],
  'migration-par-lot': ['lot', 'Migration par lot : deux images cochées et les options communes', true],
  'explorer-les-buckets': ['explorateur', 'Explorateur de buckets : filtres par plateforme et deux images cochées', true],
  'migrer-une-vm-windows': ['fiche-windows', 'Fiche Windows : état des réglages, avancement de la checklist et bouton de l’assistant', true],
  'avant-lexport-sur-la-vm': ['assistant-windows', 'Assistant Windows, étape « Avant l’export » : liste à cocher'],
}

/** Captures placées à la fin d'une section, juste avant le titre suivant. */
const CLOSING_FIGURES = {
  'résoudre-un-problème': [
    ['theme-sombre', 'Étape Conversion en style Lumière, thème sombre'],
    ['style-classique', 'Étape Configuration en style classique'],
  ],
}

/** Exemple du message final d'install.sh, montré comme du texte et non comme une image. */
const TERMINAL = `────────────────────────────────────────────────────────────
  <b>Installation terminée</b>
────────────────────────────────────────────────────────────

  Adresse        <b>https://migration.exemple.fr</b>
  Identifiant    <b>admin-7k2d</b>
  Mot de passe   <b>••••••••••••••••••••</b>
                 Notez-le maintenant : il n'est enregistré nulle part.

  RAM            16 Go (conseillé : 24 Go)
  Stockage       530 Go, dont 512 Go libres (conseillé : plus de 500 Go)
  VM Windows     pilotes installés

  <i>Avertissements</i>
  <i>!</i> RAM : 16 Go, 24 Go conseillés. Les conversions seront plus lentes
    et peuvent échouer.`

const figure = ([name, alt, narrow]) =>
  `<a class="shot${narrow ? ' narrow' : ''}" href="captures/${name}.webp"><img src="captures/${name}.webp" alt="${alt}"></a>\n`

/** Place les captures après leur titre, ou avant pour celles qui ferment une section. */
function withFigures(html) {
  const place = (out, id, insert) => {
    const heading = new RegExp(`<h(\\d) id="${id}">.*?</h\\1>\\n`)
    if (!heading.test(out)) throw new Error(`Titre introuvable pour une capture : ${id}`)
    return out.replace(heading, insert)
  }
  const opened = Object.entries(FIGURES)
    .reduce((out, [id, args]) => place(out, id, match => match + figure(args)), html)
  return Object.entries(CLOSING_FIGURES)
    .reduce((out, [id, list]) => place(out, id, match => list.map(figure).join('') + match), opened)
}

/** Entrées de sommaire : les titres de niveau 2. */
const entries = (html) => [...html.matchAll(/<h2 id="([^"]+)">(.*?)<\/h2>/g)]
  .map(([, id, title]) => `<li><a href="#${id}">${title}</a></li>`).join('')

/** Construit la page complète. @returns {string} HTML */
export function buildDoc() {
  const read = (path) => readFileSync(path, 'utf8')
  const install = renderGuide(read(join(DOCS, 'installation.md')))
    .replace('<!-- terminal -->', `<pre class="terminal" tabindex="0" aria-label="Exemple de message final du script">${TERMINAL}</pre>`)
  const source = read(join(FRONTEND, 'src/guide/guide-utilisateur.md'))
  // Titre, introduction et sommaire du guide : la page a les siens.
  const guide = withFigures(renderGuide(source.slice(source.indexOf("## L'essentiel")), GUIDE_IMAGES))
    .replace(/<p>(<img src="(captures\/[^"]+)"[^>]*>)<\/p>/g, '<a class="shot" href="$2">$1</a>')
  const toc = `<p>Installer</p><ul>${entries(install)}</ul><p>Utiliser</p><ul>${entries(guide)}</ul>`
  return read(join(FRONTEND, 'scripts/doc-template.html'))
    .replaceAll('{{repo}}', REPO)
    .replaceAll('{{sommaire}}', () => toc)
    .replace('{{installation}}', () => install)
    .replace('{{guide}}', () => guide)
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(join(DOCS, 'index.html'), buildDoc())
  console.log('docs/index.html à jour')
}

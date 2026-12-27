/**
 * Conversion du guide utilisateur (Markdown du dépôt) en HTML.
 *
 * Le même fichier est lu sur GitHub et dans l'application : les ancres des
 * titres suivent la règle de GitHub pour que le sommaire marche aux deux
 * endroits. Réservé au guide livré avec l'application : le HTML produit
 * n'est pas assaini, ne jamais lui passer un texte saisi par un utilisateur.
 */
import { Marked, Renderer } from 'marked'

/**
 * Ancre d'un titre, comme GitHub : minuscules, ponctuation retirée, espaces en tirets.
 * @example headingSlug('Étape 1 : Configuration') // 'étape-1--configuration'
 */
export function headingSlug(text) {
  return text.toLowerCase().replace(/[^\p{L}\p{N}_\- ]/gu, '').replace(/ /g, '-')
}

/**
 * Une capture peut avoir une variante Lumière : « images/x-lumiere.png » à côté
 * de « images/x.png ». La page contient alors les deux, le style courant en
 * montre une (`only-classique`, `only-lumiere`).
 *
 * @param {string} markdown texte du guide
 * @param {Record<string, string>} images chemin relatif (« ./images/x.png ») → URL servie
 * @returns {string} HTML
 */
export function renderGuide(markdown, images = {}) {
  const marked = new Marked({
    renderer: {
      heading({ tokens, depth, text }) {
        return `<h${depth} id="${headingSlug(text)}">${this.parser.parseInline(tokens)}</h${depth}>\n`
      },
      image(token) {
        if (!token.lumiere) return false // rendu habituel de marked
        const img = (href, only) => Renderer.prototype.image.call(this, { ...token, href })
          .replace('<img ', `<img class="${only}" `)
        return img(token.href, 'only-classique') + img(token.lumiere, 'only-lumiere')
      },
    },
    walkTokens(token) {
      if (token.type !== 'image') return
      const name = token.href.match(/^(.+)\.png$/)?.[1]
      token.lumiere = name && images[`./${name}-lumiere.png`]
      token.href = images[`./${token.href}`] || token.href
    },
  })
  return marked.parse(markdown)
    .replaceAll('<table>', '<div class="guide-table" tabindex="0"><table>')
    .replaceAll('</table>', '</table></div>')
}

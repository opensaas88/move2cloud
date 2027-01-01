# Deux styles, un seul DOM

L'interface a deux styles, que chacun choisit dans l'en-tête, sur l'écran de
connexion ou dans le guide :

- **lumière** : la refonte reprise de dell-stack, en blanc, gris et noir, avec un
  thème clair et un thème sombre (`frontend/src/lumiere/`) ;
- **classique** : l'écran d'origine, accent vert, toujours clair
  (`frontend/src/index.css`, `components/login.css`, `guide/guide.css`).

`<html data-style data-theme>` porte les deux choix. Le script de
`frontend/index.html` les lit dans `localStorage` (`cmt.style`, `cmt.theme`) avant
le premier affichage. Sans choix enregistré, ce sont les valeurs écrites sur la
balise `<html>` qui s'appliquent : Lumière, clair.

## Règles

- **L'écran classique ne change pas.** Toute règle de `src/lumiere/` commence par
  `[data-style="lumiere"]` ; `src/style/style.test.js` le vérifie.
- **Les couleurs passent par la palette.** Les classes Tailwind (`bg-brand-500`,
  `text-gray-400`…) lisent des variables dont `src/style/palette.js` donne la valeur
  dans chaque style. Une nuance nouvelle s'ajoute aux trois palettes.
- **Un état n'existe qu'une fois.** Pas de formulaire en double, un par style : on
  pose une classe et la feuille Lumière dispose autrement. Seul ce qui est décoratif
  ou de simple lecture peut exister dans un style et pas dans l'autre, avec
  `only-lumiere` ou `only-classique`. Quand la feuille ne suffit pas, `useStyle()`
  dit le style courant : un réglage peut changer de place, jamais être rendu deux fois.
- **Déplacer du style en ligne** vers une classe est permis si la classe porte les
  mêmes valeurs dans `index.css`.
- Les textes tiennent un contraste d'au moins 4,5:1, en clair et en sombre.
- **Les documents** (fiche Windows imprimée, rapport de migration) n'ont qu'une
  apparence.

## Vocabulaire Lumière

| Classe | Emploi |
|---|---|
| `btn btn-secondary` | action secondaire, capsule grise |
| `btn btn-primary` | action importante, capsule noire |
| `btn-cta` | *l'*action de l'écran, avec sa flèche ; une visible à la fois |
| `seg` | choix unique entre quelques boutons (`aria-pressed`) |
| `tone-ok` | rend le vert de réussite aux nuances `brand`, noires ailleurs |
| `ServerArt`, `ServerStack` | le matériel en image, dans un bloc `only-lumiere` |
| `FranceMap` | la France et les régions OVHcloud, la région choisie en vert ; même bloc |

## Feuilles

| Feuille | Écrans |
|---|---|
| `base.css` | variables, boutons, champs, composants communs |
| `coque.css` | en-tête, accueil, étapes, souveraineté, pied de page |
| `connexion.css` | connexion |
| `guide.css` | guide utilisateur |
| `configuration.css` | profils, accès S3 et OpenStack, notifications, upload |
| `conversion.css` | disque de conversion, formulaire, tableau de bord, tâches |
| `windows.css` | explorateur de buckets, fiche et assistant Windows |

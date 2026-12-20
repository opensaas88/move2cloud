/**
 * Login — Page de connexion GitHub, gabarit « Console PRA ».
 *
 * Affichée tant que l'utilisateur n'est pas authentifié (lorsque l'OAuth
 * GitHub est activé côté serveur). Le bouton déclenche une redirection pleine
 * page vers le flux OAuth GitHub géré par le backend (`githubLoginUrl()`),
 * comme avant : seule la mise en page a changé.
 *
 * Source : la maquette validée `audit/80-mockups/connexion-cloud-migration.html`
 * et le design system (`audit/70-design-system.md`, § 6, cas « SSO seul ») :
 * pas de champ, et le bouton primaire devient « Continuer avec GitHub ». Les
 * styles vivent dans `login.css`, sous le préfixe `cm-login`.
 *
 * @param {object} props
 * @param {string} [props.error] Message d'erreur à afficher dans l'encadré.
 */

import { useEffect, useState } from 'react'
import { githubLoginUrl } from '../api/client'
import './login.css'

const svg = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
}

export default function Login({ error }) {
  // Vrai entre le clic et le départ vers GitHub : `aria-busy` et indicateur.
  const [busy, setBusy] = useState(false)

  // Retour arrière depuis GitHub : la page peut revenir du cache
  // (bfcache) avec l'état « en cours » ; on le remet à zéro.
  useEffect(() => {
    const reset = (e) => { if (e.persisted) setBusy(false) }
    window.addEventListener('pageshow', reset)
    return () => window.removeEventListener('pageshow', reset)
  }, [])

  return (
    <main className="cm-login">
      <section className="cm-login-brand-panel" aria-label="Présentation de Cloud Migration">
        <div className="cm-login-arcs" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
        <div className="cm-login-brand">
          <svg {...svg} strokeWidth={1.8}>
            <path d="M12 3 4.5 6v5.6c0 4.6 3.2 8.4 7.5 9.4 4.3-1 7.5-4.8 7.5-9.4V6L12 3Z" />
            <path d="m8.8 12.2 2.2 2.2 4.3-4.4" />
          </svg>
          <span>Cloud Migration</span>
        </div>
        <div className="cm-login-story">
          <p className="cm-login-eyebrow">VMware vers OpenStack</p>
          <p className="cm-login-display">
            Migrez vos VM
            <br />
            sans perdre le fil.
          </p>
          <p className="cm-login-lede">
            Configuration du client, téléversement des disques et conversion suivis étape par
            étape, avec un journal de chaque tâche.
          </p>
          <ol className="cm-login-steps">
            <li>
              <span className="cm-login-num">01</span>
              <b>Configurer</b>
              <small>Profil client et stockage cible</small>
            </li>
            <li>
              <span className="cm-login-num">02</span>
              <b>Téléverser</b>
              <small>Disques envoyés et vérifiés</small>
            </li>
            <li>
              <span className="cm-login-num">03</span>
              <b>Convertir</b>
              <small>Image prête dans OpenStack</small>
            </li>
          </ol>
        </div>
        <p className="cm-login-signature">Chaque disque reste dans le bon espace.</p>
      </section>

      <section className="cm-login-access">
        <div className="cm-login-col">
          <p className="cm-login-pre">Migration vers</p>
          <div className="cm-login-product" role="img" aria-label="OpenStack">
            <span className="cm-login-mark" aria-hidden="true">CM</span>
            <span className="cm-login-word" aria-hidden="true">
              Open<em>Stack</em>
            </span>
          </div>
          <h1 className="cm-login-title">Cloud Migration Tool</h1>
          <p className="cm-login-sub">Connexion réservée aux opérateurs de migration.</p>

          <div className="cm-login-form" aria-busy={busy}>
            {error && (
              <div className="cm-login-alert" role="alert">
                <svg {...svg}>
                  <circle cx="12" cy="12" r="9" />
                  <path d="M12 7.5v5.5M12 16.5h.01" />
                </svg>
                <div>{error}</div>
              </div>
            )}
            <a
              href={githubLoginUrl()}
              className="cm-login-btn cm-login-btn-primary"
              onClick={() => setBusy(true)}
            >
              Continuer avec GitHub
              {busy ? (
                <svg {...svg} className="cm-login-spin">
                  <path d="M21 12a9 9 0 1 1-6.2-8.56" />
                </svg>
              ) : (
                <svg {...svg}>
                  <path d="M5 12h14M13 6l6 6-6 6" />
                </svg>
              )}
            </a>
            <p className="cm-login-note">
              Vous serez redirigé vers GitHub pour autoriser l'accès, puis ramené ici. Aucune
              donnée GitHub n'est stockée hormis votre identifiant public.
            </p>
          </div>

          <hr className="cm-login-rule" />
          <details className="cm-login-details">
            <summary>
              <svg {...svg}>
                <path d="m9 6 6 6-6 6" />
              </svg>
              Pas encore d'accès ?
            </summary>
            <p>Demandez à un administrateur d'ajouter votre compte GitHub à la liste des opérateurs.</p>
          </details>
        </div>
      </section>
    </main>
  )
}

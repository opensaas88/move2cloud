/**
 * Login — Page de connexion, gabarit « Console PRA ».
 *
 * Deux méthodes, selon ce que le serveur annonce (`GET /api/auth/config`) :
 * - **GitHub** : le bouton déclenche une redirection pleine page vers le flux
 *   OAuth géré par le backend (`githubLoginUrl()`) ;
 * - **identifiant / mot de passe** : comptes déclarés côté serveur
 *   (`LOCAL_USERS_FILE`), sans inscription ; `POST /api/auth/login`.
 *
 * Les deux : bouton GitHub, séparateur « ou », formulaire. GitHub seul : le
 * bouton, comme avant. Local seul : le formulaire seul. Aucune des deux (le
 * serveur répond sans méthode de session) : l'écran GitHub d'avant, inchangé.
 *
 * Source : maquettes validées `audit/80-mockups/connexion-cloud-migration.html`
 * puis `audit/80-mockups/cloud-migration/connexion-locale-volumetrie.html`
 * (textes du formulaire). Styles dans `login.css`, préfixe `cm-login` ; le style
 * Lumière habille le même DOM depuis `lumiere/connexion.css`.
 *
 * @param {object} props
 * @param {string} [props.error] Erreur reçue de l'extérieur (retour GitHub).
 * @param {boolean} [props.githubEnabled=true] Afficher « Continuer avec GitHub ».
 * @param {boolean} [props.localEnabled=false] Afficher le formulaire identifiant / mot de passe.
 * @param {(user: object) => void} [props.onLoggedIn] Appelé avec l'utilisateur
 *   après une connexion locale réussie (même parcours qu'avec GitHub ensuite).
 */

import { useEffect, useState } from 'react'
import { githubLoginUrl, loginLocal } from '../api/client'
import { ServerStack } from '../style/ServerArt'
import StyleToggles from '../style/StyleToggles'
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

/** Message lisible pour un échec de `POST /api/auth/login`. */
function localErrorMessage(err) {
  const status = err?.response?.status
  const detail = err?.response?.data?.detail
  if ((status === 401 || status === 429) && typeof detail === 'string') return detail
  if (status === 401) return 'Identifiant ou mot de passe incorrect.'
  return 'Connexion impossible pour le moment. Réessayez dans un instant.'
}

export default function Login({ error, githubEnabled = true, localEnabled = false, onLoggedIn }) {
  // Vrai entre le clic et le départ vers GitHub : `aria-busy` et indicateur.
  const [busy, setBusy] = useState(false)
  // Formulaire local
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState('')
  // Sans aucune méthode annoncée, on garde l'écran GitHub d'avant.
  const showGithub = githubEnabled || !localEnabled

  const handleLocalSubmit = async (e) => {
    e.preventDefault()
    if (!username.trim() || !password) {
      setLocalError('Saisissez votre identifiant et votre mot de passe.')
      return
    }
    setSubmitting(true)
    setLocalError('')
    try {
      const res = await loginLocal(username.trim(), password)
      setPassword('')
      onLoggedIn?.(res.data)
    } catch (err) {
      setPassword('')
      setLocalError(localErrorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  // Retour arrière depuis GitHub : la page peut revenir du cache
  // (bfcache) avec l'état « en cours » ; on le remet à zéro.
  useEffect(() => {
    const reset = (e) => { if (e.persisted) setBusy(false) }
    window.addEventListener('pageshow', reset)
    return () => window.removeEventListener('pageshow', reset)
  }, [])

  return (
    <main className="cm-login">
      <StyleToggles className="cm-login-switch" />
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
          <div className="only-lumiere cm-login-hardware">
            <ServerStack count={3} />
          </div>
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

          {error && (
            <div className="cm-login-alert cm-login-alert-top" role="alert">
              <svg {...svg}>
                <circle cx="12" cy="12" r="9" />
                <path d="M12 7.5v5.5M12 16.5h.01" />
              </svg>
              <div>{error}</div>
            </div>
          )}

          {showGithub && (
            <div className="cm-login-form" aria-busy={busy}>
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
              {!localEnabled && (
                <p className="cm-login-note">
                  Vous serez redirigé vers GitHub pour autoriser l'accès, puis ramené ici. Aucune
                  donnée GitHub n'est stockée hormis votre identifiant public.
                </p>
              )}
            </div>
          )}

          {showGithub && localEnabled && (
            <div className="cm-login-or" role="separator" aria-label="ou">ou</div>
          )}

          {localEnabled && (
            <form
              className="cm-login-form"
              onSubmit={handleLocalSubmit}
              noValidate
              aria-busy={submitting}
              aria-label="Connexion par identifiant"
            >
              {localError && (
                <div className="cm-login-alert" role="alert" id="cm-login-local-error">
                  <svg {...svg}>
                    <circle cx="12" cy="12" r="9" />
                    <path d="M12 7.5v5.5M12 16.5h.01" />
                  </svg>
                  <div>{localError}</div>
                </div>
              )}
              <div className="cm-login-field">
                <label htmlFor="cm-login-username">Identifiant</label>
                <input
                  id="cm-login-username"
                  name="username"
                  className="cm-login-input"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  aria-invalid={localError ? 'true' : undefined}
                  aria-describedby={localError ? 'cm-login-local-error' : undefined}
                />
              </div>
              <div className="cm-login-field">
                <label htmlFor="cm-login-password">Mot de passe</label>
                <input
                  id="cm-login-password"
                  name="password"
                  type="password"
                  className="cm-login-input"
                  autoComplete="current-password"
                  placeholder="••••••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-invalid={localError ? 'true' : undefined}
                  aria-describedby={localError ? 'cm-login-local-error' : 'cm-login-hint'}
                />
              </div>
              <button
                type="submit"
                className={`cm-login-btn ${showGithub ? 'cm-login-btn-secondary' : 'cm-login-btn-primary cm-login-btn-center btn-cta'}`}
                disabled={submitting}
              >
                {submitting && (
                  <svg {...svg} className="cm-login-spin">
                    <path d="M21 12a9 9 0 1 1-6.2-8.56" />
                  </svg>
                )}
                Se connecter
              </button>
              <p className="cm-login-hint" id="cm-login-hint">
                Comptes créés par l'administrateur du serveur. Après 5 échecs, nouvel essai
                possible dans 15 minutes.
              </p>
            </form>
          )}

          <hr className="cm-login-rule" />
          <details className="cm-login-details">
            <summary>
              <svg {...svg}>
                <path d="m9 6 6 6-6 6" />
              </svg>
              Pas encore d'accès ?
            </summary>
            <p>
              {localEnabled && !githubEnabled
                ? "Demandez à l'administrateur du serveur de vous créer un compte."
                : localEnabled
                  ? "Demandez à un administrateur d'ajouter votre compte GitHub à la liste des opérateurs, ou de vous créer un compte local."
                  : "Demandez à un administrateur d'ajouter votre compte GitHub à la liste des opérateurs."}
            </p>
          </details>
          <p className="cm-login-guide">
            <a href="/?guide" target="_blank" rel="noopener">Guide utilisateur</a>
          </p>
        </div>
      </section>
    </main>
  )
}

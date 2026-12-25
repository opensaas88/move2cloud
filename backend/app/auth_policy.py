"""
Politique d'authentification (SEC-07) : refuser une instance ouverte par défaut.

Jusqu'ici, une instance démarrée sans `API_TOKEN` ni OAuth GitHub laissait
passer toutes les routes `/api/*` : buckets clients, URL pré-signées d'écriture,
import Glance. Et une OAuth sans `GITHUB_ALLOWED_LOGINS` acceptait n'importe
quel compte GitHub. Les deux cas sont désormais refusés au démarrage, avec un
message qui dit quoi configurer. Le mode ouvert ne survit que derrière un
drapeau au nom explicite, `ALLOW_UNAUTHENTICATED_DEV=1`.
"""

from app.config import Settings

#: Message renvoyé (503) par le garde si le démarrage a été contourné.
NO_AUTH_MESSAGE = (
    "Aucune authentification configurée : définir API_TOKEN (jeton d'API, "
    "en-tête X-API-Token) et/ou GITHUB_CLIENT_ID + GITHUB_CLIENT_SECRET + "
    "GITHUB_ALLOWED_LOGINS (OAuth GitHub) et/ou LOCAL_USERS_FILE (comptes "
    "locaux identifiant / mot de passe). Sur un poste de développement "
    "uniquement, ALLOW_UNAUTHENTICATED_DEV=1 autorise le mode ouvert."
)

_OAUTH_WITHOUT_ALLOWLIST = (
    "OAuth GitHub activé (GITHUB_CLIENT_ID + GITHUB_CLIENT_SECRET) sans liste "
    "blanche : tout compte GitHub pourrait se connecter. Définir "
    "GITHUB_ALLOWED_LOGINS=login1,login2 avec les comptes autorisés."
)

_DEV_WARNING = (
    "ALLOW_UNAUTHENTICATED_DEV=1 : AUCUNE authentification, toutes les routes "
    "/api/* sont ouvertes. Réservé au poste de développement — ne jamais "
    "exposer cette instance."
)


class AuthConfigurationError(RuntimeError):
    """Configuration d'authentification refusée : l'application ne démarre pas."""


def auth_configured(cfg: Settings) -> bool:
    """Vrai si au moins une méthode d'authentification est configurée."""
    return bool(cfg.api_token) or cfg.github_oauth_enabled or cfg.local_login_enabled


def check_auth_configuration(cfg: Settings) -> list[str]:
    """
    Vérifie la configuration d'authentification avant de servir des requêtes.

    Args:
        cfg: paramètres applicatifs.

    Returns:
        list[str]: avertissements à journaliser (mode dev ouvert).

    Raises:
        AuthConfigurationError: OAuth sans liste blanche, ou aucune
            authentification sans le drapeau `ALLOW_UNAUTHENTICATED_DEV`.

    Example:
        >>> check_auth_configuration(Settings(_env_file=None, api_token="x"))
        []
    """
    # Contrôlé même avec un jeton : le jeton ne ferme pas la porte OAuth.
    if cfg.github_oauth_enabled and not cfg.github_allowed_logins:
        raise AuthConfigurationError(_OAUTH_WITHOUT_ALLOWLIST)
    if auth_configured(cfg):
        return []
    if cfg.allow_unauthenticated_dev:
        return [_DEV_WARNING]
    raise AuthConfigurationError(NO_AUTH_MESSAGE)

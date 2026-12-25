"""
Router Auth — Authentification via GitHub OAuth2 (Authorization Code).

Flux :
  1. GET  /api/auth/github/login    → redirige vers la page d'autorisation GitHub
  2. GET  /api/auth/github/callback → échange le code, ouvre une session, redirige
  3. GET  /api/auth/me              → retourne l'utilisateur connecté (ou 401)
  4. POST /api/auth/logout          → ferme la session
  5. GET  /api/auth/config          → méthodes de connexion activées (pour l'UI)
  6. POST /api/auth/login           → connexion par identifiant / mot de passe

La session est stockée dans un cookie signé (Starlette SessionMiddleware).
GitHub est activé si GITHUB_CLIENT_ID + GITHUB_CLIENT_SECRET sont configurés ;
les comptes locaux si LOCAL_USERS_FILE contient au moins un compte valide
(cf. app/local_accounts.py). Les deux ouvrent une session de même forme :
`{login, name, avatar_url, provider}`.
"""

import logging
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import local_accounts
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["Auth"])

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"


def _require_oauth_enabled():
    if not settings.github_oauth_enabled:
        raise HTTPException(
            status_code=404,
            detail="L'authentification GitHub n'est pas configurée sur ce serveur.",
        )


def _redirect_uri(request: Request) -> str:
    """URL de callback : valeur configurée, sinon dérivée de la requête."""
    if settings.github_redirect_uri:
        return settings.github_redirect_uri
    return str(request.url_for("github_callback"))


@router.get("/config", summary="Méthodes de connexion disponibles")
async def auth_config():
    """Indique au frontend si la connexion GitHub et/ou locale est disponible."""
    return {
        "github_enabled": settings.github_oauth_enabled,
        "login_url": "/api/auth/github/login" if settings.github_oauth_enabled else None,
        "local_enabled": settings.local_login_enabled,
    }


# ──────────────────────────────────────────────
#  Connexion locale (identifiant / mot de passe)
# ──────────────────────────────────────────────
#: Même message pour un identifiant inconnu et un mauvais mot de passe.
_BAD_CREDENTIALS = "Identifiant ou mot de passe incorrect."


class LocalLoginRequest(BaseModel):
    """Corps de `POST /api/auth/login`. Bornes larges, mais bornes."""

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


def _limiter_keys(request: Request, username: str) -> list[str]:
    """Clés de comptage des échecs : l'identifiant (casse ignorée) et l'IP."""
    ip = request.client.host if request.client else "inconnue"
    return [f"user:{username.strip().lower()}", f"ip:{ip}"]


def _too_many_attempts(retry_after: int) -> JSONResponse:
    minutes = max(1, -(-retry_after // 60))
    return JSONResponse(
        status_code=429,
        content={"detail": (
            "Trop de tentatives de connexion échouées. "
            f"Réessayez dans {minutes} minute{'s' if minutes > 1 else ''}."
        )},
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/login", summary="Connexion par identifiant / mot de passe")
def local_login(body: LocalLoginRequest, request: Request):
    """
    Ouvre une session pour un compte déclaré dans LOCAL_USERS_FILE.

    - 404 si la connexion locale n'est pas activée ;
    - 429 après 5 échecs en 15 minutes pour cet identifiant **ou** cette IP
      (même avec le bon mot de passe : sinon la limite ne freine rien) ;
    - 401, avec le même message, pour un identifiant inconnu ou un mauvais
      mot de passe ; un scrypt factice est calculé pour un inconnu afin que
      le temps de réponse ne trahisse pas l'existence du compte.

    Fonction synchrone à dessein : FastAPI l'exécute dans un thread, et les
    ~50 ms de scrypt ne bloquent pas la boucle d'événements (SSE, uploads).
    """
    path = settings.local_users_file
    if not local_accounts.local_login_enabled(path):
        raise HTTPException(
            status_code=404,
            detail="La connexion par identifiant n'est pas configurée sur ce serveur.",
        )

    keys = _limiter_keys(request, body.username)
    wait = local_accounts.limiter.retry_after(keys)
    if wait:
        logger.warning("Connexion locale bloquée (trop d'échecs) depuis %s.", keys[1][3:])
        return _too_many_attempts(wait)

    if not local_accounts.authenticate(path, body.username, body.password):
        local_accounts.limiter.record_failure(keys)
        # Pas d'identifiant dans le journal : il peut s'agir d'un mot de passe
        # tapé dans le mauvais champ.
        logger.warning("Échec de connexion locale depuis %s.", keys[1][3:])
        raise HTTPException(status_code=401, detail=_BAD_CREDENTIALS)

    local_accounts.limiter.reset(keys[:1])
    # Anti-fixation : la session d'avant (profil choisi, état OAuth…) est
    # vidée avant d'y écrire l'utilisateur. Le cookie étant la session
    # elle-même (signée), son contenu — donc sa valeur — change entièrement.
    request.session.clear()
    request.session["user"] = {
        "login": body.username,
        "name": body.username,
        "avatar_url": None,
        "provider": "local",
    }
    logger.info("Connexion locale réussie : %s", body.username)
    return request.session["user"]


@router.get("/me", summary="Utilisateur connecté")
async def me(request: Request):
    """Retourne l'utilisateur en session, ou 401 si non authentifié."""
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Non authentifié.")
    return user


@router.post("/logout", summary="Se déconnecter")
async def logout(request: Request):
    """Vide la session."""
    request.session.clear()
    return {"message": "Déconnecté."}


@router.get("/github/login", summary="Démarrer la connexion GitHub")
async def github_login(request: Request):
    """Redirige l'utilisateur vers la page d'autorisation GitHub."""
    _require_oauth_enabled()

    # Anti-CSRF : on mémorise un `state` en session, vérifié au callback.
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state

    params = {
        "client_id": settings.github_client_id,
        "redirect_uri": _redirect_uri(request),
        "scope": "read:user",
        "state": state,
        "allow_signup": "false",
    }
    return RedirectResponse(f"{GITHUB_AUTHORIZE_URL}?{urlencode(params)}")


@router.get("/github/callback", name="github_callback", summary="Callback OAuth GitHub")
async def github_callback(request: Request, code: str = "", state: str = ""):
    """Échange le code contre un token, charge le profil, ouvre la session."""
    _require_oauth_enabled()

    expected_state = request.session.pop("oauth_state", None)
    if not state or state != expected_state:
        raise HTTPException(status_code=400, detail="État OAuth invalide (anti-CSRF).")
    if not code:
        raise HTTPException(status_code=400, detail="Code d'autorisation manquant.")

    async with httpx.AsyncClient(timeout=15) as http:
        token_res = await http.post(
            GITHUB_TOKEN_URL,
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": _redirect_uri(request),
            },
        )
        token_data = token_res.json()
        access_token = token_data.get("access_token")
        if not access_token:
            logger.warning(f"Échec de l'échange de token GitHub : {token_data}")
            raise HTTPException(status_code=401, detail="Échange de token GitHub échoué.")

        user_res = await http.get(
            GITHUB_USER_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
        if user_res.status_code != 200:
            raise HTTPException(status_code=401, detail="Profil GitHub inaccessible.")
        gh_user = user_res.json()

    login = gh_user.get("login", "")
    # Liste blanche obligatoire (SEC-07) : vide, aucun compte n'est accepté.
    # Le démarrage refuse déjà une OAuth sans liste ; ceci ferme la porte si
    # la liste est vidée à chaud.
    allowed = settings.github_allowed_logins
    if login not in allowed:
        logger.warning(f"Connexion GitHub refusée pour '{login}' (hors liste blanche).")
        raise HTTPException(status_code=403, detail=f"Compte '{login}' non autorisé.")

    # Session neuve à la connexion : rien de ce qu'elle contenait avant
    # l'authentification (posé par un tiers, ou une session précédente) ne
    # doit survivre — même règle que la connexion locale.
    request.session.clear()
    request.session["user"] = {
        "login": login,
        "name": gh_user.get("name"),
        "avatar_url": gh_user.get("avatar_url"),
        "html_url": gh_user.get("html_url"),
        "provider": "github",
    }
    logger.info(f"Connexion GitHub réussie : {login}")
    return RedirectResponse(settings.frontend_url)

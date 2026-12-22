"""
Router Auth — Authentification via GitHub OAuth2 (Authorization Code).

Flux :
  1. GET  /api/auth/github/login    → redirige vers la page d'autorisation GitHub
  2. GET  /api/auth/github/callback → échange le code, ouvre une session, redirige
  3. GET  /api/auth/me              → retourne l'utilisateur connecté (ou 401)
  4. POST /api/auth/logout          → ferme la session
  5. GET  /api/auth/config          → indique si l'OAuth est activé (pour l'UI)

La session est stockée dans un cookie signé (Starlette SessionMiddleware).
Activé uniquement si GITHUB_CLIENT_ID + GITHUB_CLIENT_SECRET sont configurés.
"""

import logging
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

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


@router.get("/config", summary="État de l'authentification GitHub")
async def auth_config():
    """Indique au frontend si la connexion GitHub est disponible."""
    return {
        "github_enabled": settings.github_oauth_enabled,
        "login_url": "/api/auth/github/login" if settings.github_oauth_enabled else None,
    }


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

    request.session["user"] = {
        "login": login,
        "name": gh_user.get("name"),
        "avatar_url": gh_user.get("avatar_url"),
        "html_url": gh_user.get("html_url"),
    }
    logger.info(f"Connexion GitHub réussie : {login}")
    return RedirectResponse(settings.frontend_url)

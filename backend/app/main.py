"""
Point d'entrée FastAPI — Application Cloud Migration Tool.
Monte les routers, configure le CORS et le logging.

Lancement :
    uvicorn app.main:app --host 0.0.0.0 --port 8880 --reload
"""

import logging
import shutil
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from app import local_accounts
from app.auth_policy import NO_AUTH_MESSAGE, check_auth_configuration
from app.config import config_store
from app.config import settings as app_settings
from app.logging_config import setup_logging
from app.models.schemas import HealthResponse
from app.profile_session import session_profile
from app.routers import auth, conversion, s3, settings, system

# ──────────────────────────────────────────────
#  Configuration du logging (texte ou JSON structuré)
# ──────────────────────────────────────────────
setup_logging(app_settings.log_level, app_settings.log_format)
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
#  Lifecycle (startup / shutdown)
# ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gestion du cycle de vie de l'application."""
    logger.info("═" * 60)
    logger.info("  Cloud Migration Tool — Démarrage")
    logger.info("  VMDK / QCOW2 → QCOW2 → OVHcloud Glance")
    logger.info("═" * 60)
    # SEC-07 : refuser de démarrer sans authentification (lève et arrête
    # uvicorn avec un message qui dit quoi configurer).
    for warning in check_auth_configuration(app_settings):
        logger.warning(warning)
    yield
    logger.info("Cloud Migration Tool — Arrêt")


# ──────────────────────────────────────────────
#  Création de l'application FastAPI
# ──────────────────────────────────────────────
app = FastAPI(
    title="Cloud Migration Tool",
    description=(
        "API de migration d'images disque VMware (.vmdk) ou QCOW2 (.qcow2) vers "
        "OVHcloud Public Cloud. Upload vers S3, contrôles de compatibilité, "
        "conversion en QCOW2 normalisé, import dans Glance avec vérification d'intégrité."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# ──────────────────────────────────────────────
#  Middleware CORS (autoriser le frontend React)
# ──────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    # Origines configurables via la variable d'environnement CORS_ORIGINS
    allow_origins=app_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["ETag"],  # Nécessaire pour le multipart upload
)

# ──────────────────────────────────────────────
#  Authentification (jeton d'API et/ou session GitHub ou locale)
# ──────────────────────────────────────────────
# Les routes /api/auth/* (login, callback, me, config) restent toujours
# accessibles ; les autres /api/* exigent une authentification (SEC-07).
_PUBLIC_API_PREFIX = "/api/auth/"


def _session_is_valid(user, oauth: bool, local: bool) -> bool:
    """Vrai si la session porte un utilisateur dont la méthode de connexion est active."""
    if not isinstance(user, dict) or not user.get("login"):
        return False
    if user.get("provider") == "local":
        return local and local_accounts.account_exists(
            app_settings.local_users_file, user["login"]
        )
    # Sessions GitHub (y compris celles ouvertes avant l'ajout de `provider`).
    return oauth


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    # Chemin tel que le routeur le voit. `request.url` est reconstruite avec l'en-tête
    # Host, que le client choisit : elle peut désigner une autre route (CVE-2026-48710).
    path = request.scope["path"]

    # Hors API, préflight CORS, ou routes d'auth : laisser passer.
    if (
        request.method == "OPTIONS"
        or not path.startswith("/api/")
        or path.startswith(_PUBLIC_API_PREFIX)
    ):
        return await call_next(request)

    token = app_settings.api_token
    oauth = app_settings.github_oauth_enabled
    local = app_settings.local_login_enabled

    # 1) Jeton d'API (accès programmatique / CLI) — en-tête ou ?token=
    if token:
        provided = request.headers.get("X-API-Token") or request.query_params.get("token")
        if provided == token:
            return await call_next(request)

    # 2) Session navigateur, GitHub ou compte local : mêmes droits. Une session
    #    n'est reçue que si sa méthode est encore activée ; une session locale,
    #    que si son compte figure encore dans LOCAL_USERS_FILE (retirer une
    #    ligne du fichier coupe l'accès sans attendre l'expiration du cookie).
    if _session_is_valid(request.session.get("user"), oauth, local):
        return await call_next(request)

    # 3) Refus si une auth est exigée
    if token or oauth or local:
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentification requise."},
        )

    # 4) Aucune auth configurée : ouvert seulement sur drapeau explicite de dev.
    # Le démarrage refuse déjà ce cas (lifespan) ; ce 503 couvre un serveur
    # lancé sans lifespan (`--lifespan off`) ou des tests qui le contournent.
    if app_settings.allow_unauthenticated_dev:
        return await call_next(request)
    return JSONResponse(status_code=503, content={"detail": NO_AUTH_MESSAGE})


@app.middleware("http")
async def bind_session_profile(request: Request, call_next):
    """
    SEC-25 : le profil client actif est celui de la session de l'opérateur,
    pas un état global du processus. Il est attaché au contexte de la requête,
    que lisent `config_store.s3` / `.ovh` et donc tous les services.
    """
    token = config_store.bind(session_profile(request))
    try:
        return await call_next(request)
    finally:
        config_store.unbind(token)


# Cookies de session signés (OAuth GitHub, profil client actif — SEC-25). Ajouté après le
# guard pour être plus externe dans la pile → `request.session` est disponible.
app.add_middleware(
    SessionMiddleware,
    secret_key=app_settings.session_secret,
    session_cookie="cmt_session",
    same_site="lax",
    https_only=app_settings.session_cookie_secure,
)


# ──────────────────────────────────────────────
#  Métriques Prometheus (/metrics)
# ──────────────────────────────────────────────
if app_settings.enable_metrics:
    try:
        from prometheus_fastapi_instrumentator import Instrumentator

        Instrumentator().instrument(app).expose(app, include_in_schema=False)
        logger.info("Métriques Prometheus exposées sur /metrics")
    except ImportError:
        logger.warning("prometheus-fastapi-instrumentator absent : /metrics désactivé")


# ──────────────────────────────────────────────
#  Montage des routers
# ──────────────────────────────────────────────
app.include_router(auth.router)
app.include_router(settings.router)
app.include_router(s3.router)
app.include_router(conversion.router)
app.include_router(system.router)


# ──────────────────────────────────────────────
#  Endpoints racine
# ──────────────────────────────────────────────
@app.get("/", summary="Page d'accueil de l'API")
async def root():
    """Redirige vers la documentation Swagger."""
    return {
        "name": "Cloud Migration Tool API",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", response_model=HealthResponse, summary="Healthcheck")
async def health():
    """
    Vérification de l'état de santé de l'API (readiness probe) :
    présence de `qemu-img` et espace disque disponible dans TEMP_DIR.
    """
    qemu_ok = shutil.which("qemu-img") is not None

    try:
        usage = shutil.disk_usage(app_settings.temp_dir)
        free_gb = usage.free // (1024 ** 3)
        disk_ok = usage.free > (1024 ** 3)  # au moins 1 Go libre
    except OSError:
        free_gb = 0
        disk_ok = False

    status = "ok" if (qemu_ok and disk_ok) else "degraded"
    return HealthResponse(
        status=status,
        version="1.0.0",
        checks={
            "qemu_img": "ok" if qemu_ok else "missing",
            "temp_dir": app_settings.temp_dir,
            "temp_dir_free_gb": free_gb,
            "disk_space": "ok" if disk_ok else "low",
        },
    )

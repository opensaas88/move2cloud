"""
Point d'entrée FastAPI — Application Cloud Migration Tool.
Monte les routers, configure le CORS et le logging.

Lancement :
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
"""

import logging
import shutil
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings as app_settings
from app.models.schemas import HealthResponse
from app.routers import conversion, s3, settings

# ──────────────────────────────────────────────
#  Configuration du logging
# ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
#  Lifecycle (startup / shutdown)
# ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gestion du cycle de vie de l'application."""
    logger.info("═" * 60)
    logger.info("  Cloud Migration Tool — Démarrage")
    logger.info("  VMDK → QCOW2 → OVHcloud Glance")
    logger.info("═" * 60)
    yield
    logger.info("Cloud Migration Tool — Arrêt")


# ──────────────────────────────────────────────
#  Création de l'application FastAPI
# ──────────────────────────────────────────────
app = FastAPI(
    title="Cloud Migration Tool",
    description=(
        "API de migration d'images disque VMware (.vmdk) vers OVHcloud Public Cloud. "
        "Upload vers S3, conversion en QCOW2, import dans Glance."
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
#  Authentification optionnelle par jeton d'API
# ──────────────────────────────────────────────
# Si API_TOKEN est défini, toute requête /api/* doit fournir le jeton via
# l'en-tête `X-API-Token` ou le paramètre `?token=` (pour les EventSource SSE,
# qui ne peuvent pas envoyer d'en-tête personnalisé). Vide = désactivé (dev).
@app.middleware("http")
async def api_token_guard(request: Request, call_next):
    token = app_settings.api_token
    if token and request.url.path.startswith("/api/"):
        provided = request.headers.get("X-API-Token") or request.query_params.get("token")
        if provided != token:
            return JSONResponse(
                status_code=401,
                content={"detail": "Jeton d'API manquant ou invalide."},
            )
    return await call_next(request)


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
app.include_router(settings.router)
app.include_router(s3.router)
app.include_router(conversion.router)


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

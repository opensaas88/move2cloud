"""
Point d'entrée FastAPI — Application Cloud Migration Tool.
Monte les routers, configure le CORS et le logging.

Lancement :
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
"""

import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import settings, s3, conversion
from app.models.schemas import HealthResponse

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
    allow_origins=[
        "http://localhost:3000",    # Dev React
        "http://localhost:5173",    # Dev Vite
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://frontend:5173",     # Docker Compose
        "http://frontend:3000",     # Docker Compose
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["ETag"],  # Nécessaire pour le multipart upload
)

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
    """Vérification de l'état de santé de l'API."""
    return HealthResponse(status="ok", version="1.0.0")

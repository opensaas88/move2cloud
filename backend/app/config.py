"""
Configuration globale — Paramètres applicatifs + stockage des credentials.

Les paramètres (répertoire temporaire, tailles de chunk, expirations, origines
CORS, concurrence) sont centralisés via pydantic-settings et surchargeables par
variables d'environnement ou fichier `.env` (cf. `.env.example`).

Les credentials S3/OpenStack restent stockés en mémoire pour ce POC.
En production, utiliser un vault (HashiCorp Vault, OVH KMS, etc.).
"""

import os
from typing import Annotated, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.models.schemas import OVHCredentials, S3Credentials


# ──────────────────────────────────────────────
#  Paramètres applicatifs (env / .env)
# ──────────────────────────────────────────────
class Settings(BaseSettings):
    """Paramètres de l'application, surchargeables par l'environnement."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Répertoire temporaire pour les conversions (VMDK + QCOW2)
    temp_dir: str = "/tmp/cloud-migration"

    # Logging : niveau et format ("text" lisible en dev, "json" structuré en prod)
    log_level: str = "INFO"
    log_format: str = "text"

    # Taille d'une partie pour le multipart upload (100 Mo)
    multipart_chunk_size: int = 100 * 1024 * 1024

    # Expiration des URLs pré-signées (24 h : couvre les gros uploads multipart)
    presigned_url_expiry: int = 24 * 3600

    # Nombre maximum de conversions exécutées en parallèle (CPU/disque)
    max_concurrent_conversions: int = 2

    # Durée de rétention des tâches terminées (succès/échec) avant éviction, en s
    task_retention_seconds: int = 24 * 3600

    # Jeton d'API : si défini (non vide), toutes les routes /api/* exigent
    # un en-tête `X-API-Token` (ou `?token=`). Vide = authentification désactivée.
    api_token: str = ""

    # Taille maximale acceptée pour un upload VMDK (Go) — validation serveur.
    max_upload_size_gb: int = 500

    # Exposition des métriques Prometheus sur /metrics.
    enable_metrics: bool = True

    # ── Paramètres qemu-img (conversion VMDK → QCOW2) ──
    # Compression zlib : réduit la taille transférée au prix de CPU.
    qemu_compress: bool = True
    # Nombre de coroutines parallèles (`-m`) pour accélérer la conversion.
    qemu_coroutines: int = 8
    # Écritures out-of-order (`-W`) : gain de perf, désactivé si compression.
    qemu_out_of_order: bool = True

    # Origines autorisées pour le CORS (backend FastAPI + bucket Object Storage).
    # NoDecode : on désactive le décodage JSON automatique de pydantic-settings
    # pour pouvoir fournir une liste CSV (`a,b,c`) via l'environnement.
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://frontend:5173",
        "http://frontend:3000",
    ]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_csv(cls, value):
        """Accepte une liste CSV (`a,b,c`) depuis l'environnement."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


settings = Settings()

# ──────────────────────────────────────────────
#  Constantes dérivées (rétro-compatibilité des imports)
# ──────────────────────────────────────────────
TEMP_DIR = settings.temp_dir
MULTIPART_CHUNK_SIZE = settings.multipart_chunk_size
PRESIGNED_URL_EXPIRY = settings.presigned_url_expiry

os.makedirs(TEMP_DIR, exist_ok=True)


class ConfigStore:
    """
    Singleton pour stocker la configuration en mémoire.
    Thread-safe grâce au GIL Python pour les opérations simples.
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._s3: Optional[S3Credentials] = None
            cls._instance._ovh: Optional[OVHCredentials] = None
        return cls._instance

    @property
    def s3(self) -> Optional[S3Credentials]:
        return self._s3

    @s3.setter
    def s3(self, value: S3Credentials):
        self._s3 = value

    @property
    def ovh(self) -> Optional[OVHCredentials]:
        return self._ovh

    @ovh.setter
    def ovh(self, value: OVHCredentials):
        self._ovh = value

    @property
    def is_configured(self) -> bool:
        """Vérifie que les deux jeux de credentials sont renseignés."""
        return self._s3 is not None and self._ovh is not None

    def reset(self):
        """Réinitialise toute la configuration."""
        self._s3 = None
        self._ovh = None


# Instance globale
config_store = ConfigStore()

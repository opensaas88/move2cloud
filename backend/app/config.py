"""
Configuration globale — Stockage en mémoire des credentials.
En production, utiliser un vault (HashiCorp Vault, AWS Secrets Manager, etc.).
Pour ce POC, on stocke les credentials en mémoire côté serveur.
"""

import os
from typing import Optional
from app.models.schemas import S3Credentials, OVHCredentials

# ──────────────────────────────────────────────
#  Répertoire temporaire pour les conversions
# ──────────────────────────────────────────────
TEMP_DIR = os.environ.get("TEMP_DIR", "/tmp/cloud-migration")
os.makedirs(TEMP_DIR, exist_ok=True)

# Taille maximale d'une partie pour le multipart upload (100 Mo)
MULTIPART_CHUNK_SIZE = 100 * 1024 * 1024  # 100 Mo

# Expiration des URLs pré-signées (1 heure)
PRESIGNED_URL_EXPIRY = 3600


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

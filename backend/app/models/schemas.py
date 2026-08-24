"""
Schémas Pydantic — Validation des données entrantes/sortantes.
Tous les modèles utilisés par l'API sont définis ici pour centraliser
la logique de validation et la documentation OpenAPI.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


def _utc_now_iso() -> str:
    """Horodatage ISO 8601 en UTC (pour created_at / updated_at)."""
    return datetime.now(timezone.utc).isoformat()


# ──────────────────────────────────────────────
#  Énumérations
# ──────────────────────────────────────────────

class TaskStatus(str, Enum):
    """États possibles d'une tâche de conversion."""
    PENDING = "pending"
    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    UPLOADING_GLANCE = "uploading_glance"
    COMPLETED = "completed"
    FAILED = "failed"


class OSType(str, Enum):
    """Type de système d'exploitation du guest VM."""
    LINUX = "linux"
    WINDOWS = "windows"


# ──────────────────────────────────────────────
#  Credentials & Configuration
# ──────────────────────────────────────────────

class S3Credentials(BaseModel):
    """Identifiants d'accès OVHcloud Object Storage (S3-compatible)."""
    access_key: str = Field(..., description="OVH S3 Access Key")
    secret_key: str = Field(..., description="OVH S3 Secret Key")
    region: str = Field(default="gra", description="Région OVH (gra, sbg, rbx)")
    bucket_name: str = Field(..., description="Nom du bucket Object Storage")
    endpoint_url: str = Field(
        default="https://s3.gra.io.cloud.ovh.net",
        description="Endpoint S3 OVHcloud"
    )


class OVHCredentials(BaseModel):
    """Identifiants OpenStack pour OVHcloud Public Cloud."""
    auth_url: str = Field(
        default="https://auth.cloud.ovh.net/v3",
        description="URL d'authentification Keystone"
    )
    project_id: str = Field(..., description="ID du projet OVH Public Cloud")
    username: str = Field(..., description="Nom d'utilisateur OpenStack")
    password: str = Field(..., description="Mot de passe OpenStack")
    region: str = Field(default="GRA11", description="Région OVH (ex: GRA11, SBG5)")
    user_domain_name: str = Field(default="Default", description="Domaine utilisateur")


class AppConfig(BaseModel):
    """Configuration complète de l'application (S3 + OVH)."""
    s3: S3Credentials
    ovh: OVHCredentials


# ──────────────────────────────────────────────
#  Profils clients (multi-tenant MSP)
# ──────────────────────────────────────────────

class ProfileSummary(BaseModel):
    """Résumé non sensible d'un profil client (sans secrets)."""
    name: str
    active: bool = False
    s3_configured: bool = False
    ovh_configured: bool = False
    s3_bucket: Optional[str] = None
    s3_region: Optional[str] = None
    ovh_region: Optional[str] = None


class ProfileRequest(BaseModel):
    """Requête de création/sélection d'un profil client."""
    name: str = Field(..., min_length=1, max_length=64, description="Nom du profil client")


# ──────────────────────────────────────────────
#  Notifications de fin de migration
# ──────────────────────────────────────────────

class NotificationConfig(BaseModel):
    """Configuration runtime des notifications de fin de migration."""
    webhook_url: str = Field(
        default="", description="Webhook Slack / Teams / JSON générique"
    )
    notify_on: str = Field(
        default="all", description="Filtre : all | success | failure"
    )
    email_to: list[str] = Field(
        default_factory=list, description="Destinataires e-mail (SMTP)"
    )

    @field_validator("notify_on")
    @classmethod
    def _validate_notify_on(cls, value: str) -> str:
        allowed = {"all", "success", "failure"}
        if value not in allowed:
            raise ValueError(f"notify_on doit être l'un de {sorted(allowed)}")
        return value

    @field_validator("webhook_url")
    @classmethod
    def _validate_webhook_url(cls, value: str) -> str:
        """Restreint le webhook aux schémas http(s) (garde-fou anti-SSRF)."""
        candidate = (value or "").strip()
        if candidate and not candidate.startswith(("http://", "https://")):
            raise ValueError("L'URL du webhook doit commencer par http:// ou https://")
        return candidate


class NotificationStatus(BaseModel):
    """État effectif des notifications (sans secrets SMTP)."""
    webhook_configured: bool = False
    webhook_kind: Optional[str] = None
    email_configured: bool = False
    email_recipients: int = 0
    notify_on: str = "all"


# ──────────────────────────────────────────────
#  Upload & Pre-signed URL
# ──────────────────────────────────────────────

class PresignedURLRequest(BaseModel):
    """Requête pour générer une URL pré-signée S3."""
    filename: str = Field(..., description="Nom du fichier VMDK à uploader")
    content_type: str = Field(
        default="application/octet-stream",
        description="Type MIME du fichier"
    )
    # Taille en octets pour le multipart upload
    file_size: Optional[int] = Field(None, description="Taille du fichier en octets")


class PresignedURLResponse(BaseModel):
    """Réponse contenant l'URL pré-signée et les métadonnées."""
    upload_url: str
    fields: dict = Field(default_factory=dict, description="Champs POST pour upload")
    s3_key: str = Field(..., description="Clé de l'objet dans S3")
    method: str = Field(default="PUT", description="Méthode HTTP à utiliser")


class MultipartInitResponse(BaseModel):
    """Réponse d'initialisation d'un upload multipart S3."""
    upload_id: str
    s3_key: str
    part_urls: list[str] = Field(
        default_factory=list,
        description="URLs pré-signées pour chaque partie"
    )


class MultipartCompleteRequest(BaseModel):
    """Requête pour finaliser un upload multipart."""
    s3_key: str
    upload_id: str
    parts: list[dict] = Field(
        ...,
        description="Liste des {PartNumber, ETag} pour chaque partie uploadée"
    )


class MultipartRefreshRequest(BaseModel):
    """Requête pour régénérer les URLs pré-signées d'un upload multipart en cours."""
    s3_key: str
    upload_id: str
    num_parts: int = Field(..., gt=0, description="Nombre total de parties")


# ──────────────────────────────────────────────
#  Tâches de conversion
# ──────────────────────────────────────────────

class ConversionRequest(BaseModel):
    """Requête de conversion VMDK → QCOW2 + import Glance."""
    s3_key: str = Field(..., description="Clé de l'objet VMDK dans S3")
    image_name: str = Field(..., description="Nom de l'image dans Glance")
    disk_format: str = Field(default="qcow2", description="Format cible")
    min_disk_gb: int = Field(default=0, description="Taille minimale du disque en Go")
    min_ram_mb: int = Field(default=0, description="RAM minimale en Mo")
    disk_bus: str = Field(
        default="scsi",
        description="Bus disque Glance : scsi (performant OVH, recommandé), ide (compatible legacy)"
    )
    os_type: str = Field(
        default="linux",
        description="Type d'OS : linux ou windows (affecte les propriétés Glance)"
    )


class TaskInfo(BaseModel):
    """Informations sur une tâche de conversion en cours."""
    task_id: str
    status: TaskStatus
    progress: int = Field(default=0, ge=0, le=100, description="Progression 0-100%")
    message: str = Field(default="", description="Message d'état détaillé")
    s3_key: Optional[str] = None
    image_name: Optional[str] = None
    glance_image_id: Optional[str] = None
    error: Optional[str] = None
    created_at: str = Field(default_factory=_utc_now_iso, description="Date de création (ISO UTC)")
    updated_at: str = Field(default_factory=_utc_now_iso, description="Dernière mise à jour (ISO UTC)")
    # Métadonnées de migration (pour le rapport et le dimensionnement)
    region: Optional[str] = Field(default=None, description="Région OVH de destination")
    source_size_bytes: Optional[int] = Field(default=None, description="Taille du VMDK source")
    qcow2_size_bytes: Optional[int] = Field(default=None, description="Taille du QCOW2 généré")
    min_disk_gb: Optional[int] = None
    min_ram_mb: Optional[int] = None
    disk_bus: Optional[str] = None
    os_type: Optional[str] = None
    # Profil client (multi-tenant MSP) à l'origine de la migration
    profile: Optional[str] = Field(default=None, description="Profil client actif")
    # Empreintes d'intégrité (preuve de non-altération, audit)
    source_sha256: Optional[str] = Field(
        default=None, description="SHA-256 du VMDK source téléchargé"
    )
    qcow2_sha256: Optional[str] = Field(
        default=None, description="SHA-256 du QCOW2 généré"
    )


class FlavorInfo(BaseModel):
    """Informations sur un flavor OVHcloud."""
    id: str
    name: str
    vcpus: int
    ram_mb: int
    disk_gb: int
    is_public: bool = True


# ──────────────────────────────────────────────
#  Réponses génériques
# ──────────────────────────────────────────────

class HealthResponse(BaseModel):
    """Réponse du healthcheck (readiness)."""
    status: str = "ok"
    version: str = "1.0.0"
    checks: dict = Field(
        default_factory=dict,
        description="Détail des vérifications (qemu-img, espace disque…)"
    )


class S3ObjectInfo(BaseModel):
    """Informations sur un objet S3."""
    key: str
    size: int
    last_modified: str
    storage_class: Optional[str] = None

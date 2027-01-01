"""
Schémas Pydantic — Validation des données entrantes/sortantes.
Tous les modèles utilisés par l'API sont définis ici pour centraliser
la logique de validation et la documentation OpenAPI.
"""

import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import PurePosixPath
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.services import ssrf_guard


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


class SourceFormat(str, Enum):
    """
    Formats source acceptés pour la migration.

    `OVA` et `VZDUMP` sont des archives de VM dont le disque de démarrage est
    extrait avant conversion ; `RAW` est le format interne d'un disque extrait
    d'une sauvegarde vzdump (jamais accepté directement en entrée).
    """
    VMDK = "vmdk"
    QCOW2 = "qcow2"
    OVA = "ova"        # archive OVF VMware (tar : .ovf + .mf + .vmdk)
    VZDUMP = "vzdump"  # sauvegarde Proxmox VE au format VMA (.vma[.zst|.gz|.lzo])
    RAW = "raw"        # interne : disque brut extrait d'une archive VMA


# Formats « archive de VM » : le disque est extrait avant la conversion.
ARCHIVE_FORMATS = frozenset({SourceFormat.OVA, SourceFormat.VZDUMP})


class SourcePlatform(str, Enum):
    """Plateforme de virtualisation d'origine supposée d'une image (d'après son nom)."""
    VMWARE = "vmware"      # .vmdk (vSphere / ESXi / Workstation)
    PROXMOX = "proxmox"    # .qcow2 nommé selon la convention Proxmox VE
    KVM = "kvm"            # .qcow2 générique (libvirt, OpenStack…)


class DiskBus(str, Enum):
    """Bus disque exposé à la VM par Nova (propriété Glance `hw_disk_bus`)."""
    SCSI = "scsi"      # virtio-scsi — recommandé OVHcloud
    VIRTIO = "virtio"  # virtio-blk
    IDE = "ide"        # émulation legacy (Windows sans pilotes VirtIO)


class FirmwareType(str, Enum):
    """Firmware de démarrage de l'instance (propriété Glance `hw_firmware_type`)."""
    AUTO = "auto"  # déduit de la table de partitions de l'image
    BIOS = "bios"
    UEFI = "uefi"


class GuestPreparation(str, Enum):
    """Préparation du système invité avant import (pilotes VirtIO, configuration KVM)."""
    AUTO = "auto"          # virt-v2v pour Windows si disponible
    VIRT_V2V = "virt-v2v"  # toujours (Windows ou Linux) ; bloquant si indisponible
    NONE = "none"          # aucune préparation


class CheckLevel(str, Enum):
    """Sévérité d'un contrôle de compatibilité."""
    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"  # bloquant : la migration est interrompue


# Extensions de fichier acceptées → format source attendu.
SUPPORTED_DISK_EXTENSIONS: dict[str, SourceFormat] = {
    ".vmdk": SourceFormat.VMDK,
    ".qcow2": SourceFormat.QCOW2,
    ".ova": SourceFormat.OVA,
    ".vma": SourceFormat.VZDUMP,
    ".vma.zst": SourceFormat.VZDUMP,
    ".vma.gz": SourceFormat.VZDUMP,
    ".vma.lzo": SourceFormat.VZDUMP,
}

# Nom de fichier d'upload : caractères usuels (lettres Unicode, chiffres, espace,
# `. _ - ( ) +`), sans séparateur de chemin ni caractère de contrôle.
_SAFE_FILENAME_RE = re.compile(r"^[\w][\w .()+-]{0,199}$")

# Caractères de contrôle interdits dans les noms (logs, en-têtes HTTP, Glance).
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def source_format_from_filename(name: str) -> SourceFormat:
    """
    Déduit le format source attendu à partir de l'extension du fichier.

    Args:
        name: Nom ou clé S3 du fichier (`vm.vmdk`, `uploads/vm.QCOW2`…).

    Returns:
        Le `SourceFormat` correspondant à l'extension.

    Raises:
        ValueError: si l'extension n'est pas supportée.

    Example:
        >>> source_format_from_filename("srv-web01.vmdk")
        <SourceFormat.VMDK: 'vmdk'>
    """
    lowered = PurePosixPath(name).name.lower()
    # Extension la plus longue d'abord (`.vma.zst` avant `.zst`).
    for extension in sorted(SUPPORTED_DISK_EXTENSIONS, key=len, reverse=True):
        if lowered.endswith(extension) and len(lowered) > len(extension):
            return SUPPORTED_DISK_EXTENSIONS[extension]
    suffix = PurePosixPath(name).suffix.lower()
    allowed = ", ".join(SUPPORTED_DISK_EXTENSIONS)
    raise ValueError(
        f"Format non supporté ({suffix or 'sans extension'}) : extensions acceptées {allowed}."
    )


def strip_source_extension(name: str) -> str:
    """
    Nom de fichier sans chemin ni extension supportée.

    Example:
        >>> strip_source_extension("dumps/vzdump-qemu-101-2026_01_01-00_00_00.vma.zst")
        'vzdump-qemu-101-2026_01_01-00_00_00'
    """
    base = PurePosixPath(name).name
    for extension in sorted(SUPPORTED_DISK_EXTENSIONS, key=len, reverse=True):
        if base.lower().endswith(extension):
            return base[: -len(extension)]
    return PurePosixPath(base).stem


# Nom de bucket S3 valide (règles AWS/OVH : 3-63 caractères, minuscules).
BUCKET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def validate_bucket_name(bucket: str) -> str:
    """
    Valide un nom de bucket S3.

    Raises:
        ValueError: nom non conforme aux règles S3.
    """
    if not BUCKET_NAME_RE.fullmatch(bucket or "") or ".." in bucket:
        raise ValueError(f"Nom de bucket invalide : {bucket!r}.")
    return bucket


def validate_s3_key(value: str) -> str:
    """
    Valide la clé S3 d'une image source.

    Raises:
        ValueError: clé vide, absolue, avec `..`, caractère de contrôle ou
            extension non supportée.
    """
    if not value or value.startswith("/") or ".." in value.split("/") or _CONTROL_CHARS_RE.search(value):
        raise ValueError("Clé S3 invalide.")
    source_format_from_filename(value)
    return value


def validate_upload_filename(name: str) -> str:
    """
    Valide un nom de fichier d'upload (anti path-traversal dans la clé S3).

    Args:
        name: Nom de fichier fourni par le client.

    Returns:
        Le nom validé (inchangé).

    Raises:
        ValueError: nom vide, avec séparateur de chemin, caractère interdit ou
            extension non supportée.
    """
    if not name or not _SAFE_FILENAME_RE.fullmatch(name) or ".." in name:
        raise ValueError(
            "Nom de fichier invalide : utilisez lettres, chiffres, espaces et . _ - ( ) +, "
            "sans '/' ni '..'."
        )
    source_format_from_filename(name)
    return name


# ──────────────────────────────────────────────
#  Credentials & Configuration
# ──────────────────────────────────────────────

class S3Credentials(BaseModel):
    """Identifiants d'accès OVHcloud Object Storage (S3-compatible)."""
    access_key: str = Field(..., description="OVH S3 Access Key")
    secret_key: str = Field(..., description="OVH S3 Secret Key")
    region: str = Field(default="gra", description="Région OVH (gra, sbg, rbx, eu-west-par)")
    bucket_name: str = Field(..., description="Nom du bucket Object Storage")
    endpoint_url: str = Field(
        default="https://s3.gra.io.cloud.ovh.net",
        description="Endpoint S3 OVHcloud"
    )

    @field_validator("endpoint_url")
    @classmethod
    def _validate_endpoint_url(cls, value: str) -> str:
        """SEC-20 : http(s) seulement, ni IP interne ni localhost (revérifié à l'usage)."""
        candidate = (value or "").strip()
        return ssrf_guard.valider_url(candidate) if candidate else candidate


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

    @field_validator("auth_url")
    @classmethod
    def _validate_auth_url(cls, value: str) -> str:
        """SEC-20 : l'auth_url reçoit le mot de passe OpenStack ; ni IP interne ni localhost."""
        return ssrf_guard.valider_url(value)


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
        """Restreint le webhook à http(s), sans IP interne ni localhost (SEC-20).

        Un nom d'hôte est revérifié après résolution à chaque envoi.
        """
        candidate = (value or "").strip()
        if candidate and not candidate.startswith(("http://", "https://")):
            raise ValueError("L'URL du webhook doit commencer par http:// ou https://")
        return ssrf_guard.valider_url(candidate) if candidate else candidate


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
    filename: str = Field(..., description="Nom du fichier disque (.vmdk / .qcow2) à uploader")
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
    """
    Requête de migration d'une image disque (VMDK ou QCOW2) vers Glance.

    Le format source est déduit de l'extension de `s3_key` puis vérifié sur le
    contenu réel du fichier (signature) par le pipeline.

    Example:
        >>> ConversionRequest(s3_key="vmdk-uploads/web01.qcow2", image_name="web01")
    """
    s3_key: str = Field(..., description="Clé de l'objet disque (.vmdk / .qcow2) dans S3")
    bucket: Optional[str] = Field(
        default=None,
        description="Bucket source (même compte Object Storage) ; défaut : bucket configuré",
    )
    image_name: str = Field(..., min_length=1, max_length=255, description="Nom de l'image dans Glance")
    disk_format: str = Field(default="qcow2", description="Format cible (toujours qcow2)")
    min_disk_gb: int = Field(default=0, ge=0, le=65536, description="Taille minimale du disque en Go")
    min_ram_mb: int = Field(default=0, ge=0, le=16 * 1024 * 1024, description="RAM minimale en Mo")
    disk_bus: DiskBus = Field(
        default=DiskBus.SCSI,
        description="Bus disque Glance : scsi (virtio-scsi, recommandé OVH), virtio (virtio-blk), ide (legacy)"
    )
    os_type: OSType = Field(
        default=OSType.LINUX,
        description="Type d'OS : linux ou windows (affecte les propriétés Glance)"
    )
    firmware: FirmwareType = Field(
        default=FirmwareType.AUTO,
        description="Firmware de démarrage : auto (détecté via la table de partitions), bios ou uefi"
    )
    guest_preparation: GuestPreparation = Field(
        default=GuestPreparation.AUTO,
        description="Préparation de l'invité par virt-v2v : auto (Windows), virt-v2v (toujours) ou none",
    )

    @field_validator("s3_key")
    @classmethod
    def _validate_s3_key(cls, value: str) -> str:
        """Refuse les clés hors format supporté ou contenant une traversée de chemin."""
        return validate_s3_key(value)

    @field_validator("bucket")
    @classmethod
    def _validate_bucket(cls, value: Optional[str]) -> Optional[str]:
        """Nom de bucket conforme aux règles S3 (vide = bucket configuré)."""
        return validate_bucket_name(value) if value else None

    @field_validator("image_name")
    @classmethod
    def _validate_image_name(cls, value: str) -> str:
        """Nom Glance : non vide après nettoyage, sans caractère de contrôle."""
        cleaned = value.strip()
        if not cleaned or _CONTROL_CHARS_RE.search(cleaned):
            raise ValueError("Nom d'image invalide (vide ou caractères de contrôle).")
        return cleaned

    @field_validator("disk_format")
    @classmethod
    def _validate_disk_format(cls, value: str) -> str:
        """Seul qcow2 est produit (format natif KVM d'OVHcloud)."""
        if value != "qcow2":
            raise ValueError("Seul le format cible qcow2 est supporté.")
        return value


class CompatibilityCheck(BaseModel):
    """Résultat d'un contrôle de compatibilité unitaire."""
    code: str = Field(..., description="Identifiant stable du contrôle (ex. vmdk.create_type)")
    level: CheckLevel
    message: str


class ArchiveSummary(BaseModel):
    """
    Informations lues dans une archive de VM (descripteur OVF ou configuration
    Proxmox `qemu-server.conf` d'une sauvegarde vzdump).
    """
    format: SourceFormat
    vm_name: Optional[str] = None
    guest_os: Optional[str] = Field(default=None, description="OS déclaré (osType VMware / ostype Proxmox)")
    os_type: Optional[OSType] = Field(default=None, description="Famille d'OS déduite")
    firmware: Optional[FirmwareType] = Field(default=None, description="Firmware déclaré par la VM")
    memory_mb: Optional[int] = None
    cpus: Optional[int] = None
    boot_disk: Optional[str] = Field(default=None, description="Disque extrait et migré")
    boot_disk_size_bytes: Optional[int] = None
    controller: Optional[str] = Field(default=None, description="Contrôleur disque d'origine")
    other_disks: list[str] = Field(default_factory=list, description="Disques non migrés")


class CompatibilityReport(BaseModel):
    """Synthèse des contrôles de compatibilité source → OVHcloud."""
    source_format: Optional[SourceFormat] = None
    virtual_size_bytes: Optional[int] = None
    vmdk_create_type: Optional[str] = None
    vmdk_adapter_type: Optional[str] = None
    qcow2_version: Optional[int] = None
    partition_table: Optional[str] = Field(default=None, description="mbr | gpt | none")
    detected_firmware: Optional[FirmwareType] = None
    archive: Optional[ArchiveSummary] = Field(default=None, description="Archive OVA / vzdump source")
    checks: list[CompatibilityCheck] = Field(default_factory=list)

    def add(self, code: str, level: CheckLevel, message: str) -> None:
        """Ajoute un contrôle au rapport."""
        self.checks.append(CompatibilityCheck(code=code, level=level, message=message))

    @property
    def errors(self) -> list[CompatibilityCheck]:
        """Contrôles bloquants."""
        return [c for c in self.checks if c.level == CheckLevel.ERROR]

    @property
    def warnings(self) -> list[CompatibilityCheck]:
        """Contrôles non bloquants nécessitant l'attention de l'opérateur."""
        return [c for c in self.checks if c.level == CheckLevel.WARNING]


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
    source_size_bytes: Optional[int] = Field(default=None, description="Taille du fichier source")
    qcow2_size_bytes: Optional[int] = Field(default=None, description="Taille du QCOW2 généré")
    min_disk_gb: Optional[int] = None
    min_ram_mb: Optional[int] = None
    disk_bus: Optional[str] = None
    os_type: Optional[str] = None
    # Bucket source et plateforme d'origine (exploration multi-buckets)
    bucket: Optional[str] = Field(default=None, description="Bucket source de l'image")
    source_platform: Optional[str] = Field(default=None, description="vmware / proxmox / kvm")
    # Format source (vmdk / qcow2) et firmware retenu pour l'image Glance
    source_format: Optional[str] = Field(default=None, description="Format source (vmdk/qcow2)")
    firmware: Optional[str] = Field(default=None, description="Firmware demandé puis retenu (auto/bios/uefi)")
    guest_preparation: Optional[str] = Field(
        default=None, description="Préparation demandée (auto/virt-v2v/none) puis appliquée (virt-v2v/none)"
    )
    # Contrôles de compatibilité (pré-vol, source, conversion, démarrage)
    compatibility: Optional[CompatibilityReport] = None
    # Profil client (multi-tenant MSP) à l'origine de la migration
    profile: Optional[str] = Field(default=None, description="Profil client actif")
    # Empreintes d'intégrité (preuve de non-altération, audit)
    source_sha256: Optional[str] = Field(
        default=None, description="SHA-256 du fichier source (VMDK/QCOW2) téléchargé"
    )
    qcow2_sha256: Optional[str] = Field(
        default=None, description="SHA-256 du QCOW2 généré"
    )


class PreflightRequest(BaseModel):
    """Pré-vérification d'une image (en-tête lu par requête Range, sans migration)."""
    s3_key: str = Field(..., description="Clé de l'objet disque (.vmdk / .qcow2)")
    bucket: Optional[str] = Field(default=None, description="Bucket source ; défaut : bucket configuré")

    @field_validator("s3_key")
    @classmethod
    def _validate_s3_key(cls, value: str) -> str:
        """Mêmes règles que pour une migration."""
        return validate_s3_key(value)

    @field_validator("bucket")
    @classmethod
    def _validate_bucket(cls, value: Optional[str]) -> Optional[str]:
        """Nom de bucket conforme aux règles S3."""
        return validate_bucket_name(value) if value else None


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

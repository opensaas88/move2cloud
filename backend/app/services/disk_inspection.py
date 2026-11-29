"""
Inspection des images disque — contrôles de compatibilité VMDK / QCOW2 → OVHcloud.

Les contrôles sont appliqués du moins coûteux au plus coûteux :

  1. **Signature / en-tête (pur Python, sans qemu-img)** — exécuté au pré-vol sur
     les premiers octets de l'objet S3 (requête Range), puis sur le fichier
     téléchargé. Refuse les constructions dangereuses ou non portables AVANT
     tout appel à qemu-img : fichier de base (backing file), data-file externe,
     chiffrement, VMDK multi-fichiers ou delta de snapshot. Les extents/backing
     externes sont un vecteur connu de lecture de fichiers de l'hôte par
     qemu-img (cf. CVE-2024-32498 / OSSA-2024-001 sur Glance).
  2. **qemu-img info / check** (bornés en CPU et mémoire via `prlimit`) —
     cohérence des métadonnées, taille virtuelle, corruption.
  3. **Table de partitions de l'image convertie (MBR / GPT)** — détermination
     du firmware (BIOS / UEFI) et sécurité d'une réduction de taille virtuelle.

Toutes les fonctions enrichissent un `CompatibilityReport` ; les contrôles de
niveau `ERROR` sont bloquants (`raise_if_incompatible`).

Example:
    >>> report = CompatibilityReport()
    >>> with open("web01.vmdk", "rb") as fh:
    ...     inspect_header(fh.read(1024 * 1024), SourceFormat.VMDK, report)
    >>> raise_if_incompatible(report)
"""

import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import uuid
from dataclasses import dataclass, field
from typing import Optional

from app.config import settings
from app.models.schemas import (
    CheckLevel,
    CompatibilityReport,
    DiskBus,
    FirmwareType,
    OSType,
    SourceFormat,
)

logger = logging.getLogger(__name__)

GIB = 1024**3
SECTOR_SIZE = 512

# ──────────────────────────────────────────────
#  Signatures de formats
# ──────────────────────────────────────────────
QCOW2_MAGIC = b"QFI\xfb"
VMDK_SPARSE_MAGIC = b"KDMV"           # monolithicSparse / streamOptimized
VMDK_COWD_MAGIC = b"COWD"             # vmfsSparse (delta de snapshot ESX)
VMDK_DESCRIPTOR_PREFIX = b"# Disk DescriptorFile"

# Formats étrangers reconnus, pour un message d'erreur explicite.
_FOREIGN_SIGNATURES: dict[bytes, str] = {
    b"vhdxfile": "VHDX (Hyper-V)",
    b"conectix": "VHD (Hyper-V / Azure)",
    b"<<< ": "VDI (VirtualBox)",
}

# Sous-formats VMDK autonomes (un seul fichier, données incluses).
SUPPORTED_VMDK_CREATE_TYPES = {"monolithicSparse", "streamOptimized"}
# Sous-formats VMDK correspondant à un disque delta (snapshot).
_VMDK_DELTA_CREATE_TYPES = {"vmfsSparse", "seSparse", "vsanSparse"}
# parentCID d'un disque sans parent.
_VMDK_NO_PARENT_CID = "ffffffff"
# Taille max d'un descripteur VMDK embarqué (garde-fou contre un en-tête forgé).
_MAX_VMDK_DESCRIPTOR_BYTES = 64 * 1024

# Bits `incompatible_features` de l'en-tête QCOW2 v3.
_QCOW2_INCOMPAT_DIRTY = 1 << 0
_QCOW2_INCOMPAT_CORRUPT = 1 << 1
_QCOW2_INCOMPAT_DATA_FILE = 1 << 2
_QCOW2_INCOMPAT_KNOWN = (1 << 5) - 1  # dirty, corrupt, data-file, compression, extended-L2

# GUIDs de type de partition GPT (stockés en little-endian mixte → bytes_le).
_GPT_ESP_GUID = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B").bytes_le
_GPT_BIOS_BOOT_GUID = uuid.UUID("21686148-6449-6E6F-744E-656564454649").bytes_le
# Zone de secours GPT en fin de disque : 32 secteurs d'entrées + 1 en-tête.
_GPT_BACKUP_SECTORS = 33
# Secteurs lus en tête de l'image convertie : MBR + en-tête GPT + 128 entrées.
DISK_HEAD_SECTORS = 34

_MBR_TYPE_GPT_PROTECTIVE = 0xEE
_MBR_TYPE_EFI = 0xEF


class QemuImgError(RuntimeError):
    """Échec d'exécution de qemu-img (commande introuvable, timeout, erreur)."""


class IncompatibleImageError(RuntimeError):
    """
    L'image source n'est pas compatible avec une migration vers OVHcloud.

    Attributes:
        report: rapport complet ; `report.errors` liste les causes bloquantes.
    """

    def __init__(self, report: CompatibilityReport):
        self.report = report
        reasons = " ; ".join(check.message for check in report.errors)
        super().__init__(f"Image incompatible : {reasons}")


def raise_if_incompatible(report: CompatibilityReport) -> None:
    """
    Lève `IncompatibleImageError` si le rapport contient un contrôle bloquant.

    Raises:
        IncompatibleImageError: au moins un contrôle de niveau ERROR.
    """
    if report.errors:
        raise IncompatibleImageError(report)


def _fmt_gib(num_bytes: int) -> str:
    """Formate une taille en Go (Gio) avec une décimale."""
    return f"{num_bytes / GIB:.1f} Go"


# ──────────────────────────────────────────────
#  1. Signature & en-tête (pur Python)
# ──────────────────────────────────────────────

def sniff_format(data: bytes) -> Optional[str]:
    """
    Identifie le format d'une image à partir de ses premiers octets.

    Args:
        data: début du fichier (≥ 8 octets).

    Returns:
        `"qcow2"`, `"vmdk"` (sparse, fichier unique), `"vmdk-descriptor"`
        (descripteur texte d'un VMDK multi-fichiers), `"vmdk-cowd"` (delta ESX),
        le libellé d'un format étranger reconnu, ou None si inconnu (raw, ISO…).
    """
    if data.startswith(QCOW2_MAGIC):
        return SourceFormat.QCOW2.value
    if data.startswith(VMDK_SPARSE_MAGIC):
        return SourceFormat.VMDK.value
    if data.startswith(VMDK_COWD_MAGIC):
        return "vmdk-cowd"
    if data.lstrip().startswith(VMDK_DESCRIPTOR_PREFIX):
        return "vmdk-descriptor"
    for magic, label in _FOREIGN_SIGNATURES.items():
        if data.startswith(magic):
            return label
    return None


@dataclass
class VmdkDescriptor:
    """Champs utiles d'un descripteur VMDK (texte `# Disk DescriptorFile`)."""
    create_type: Optional[str] = None
    parent_cid: Optional[str] = None
    extents: list[tuple[str, str]] = field(default_factory=list)  # (type, fichier)
    adapter_type: Optional[str] = None
    hw_version: Optional[str] = None


_EXTENT_RE = re.compile(r'^(?:RW|RDONLY|NOACCESS)\s+\d+\s+(\w+)(?:\s+"([^"]*)")?')
_KEY_VALUE_RE = re.compile(r'^([\w.]+)\s*=\s*"?([^"]*?)"?\s*$')


def parse_vmdk_descriptor(text: str) -> VmdkDescriptor:
    """
    Analyse un descripteur VMDK.

    Args:
        text: contenu texte du descripteur (embarqué ou fichier séparé).

    Returns:
        Un `VmdkDescriptor` (champs absents à None).

    Example:
        >>> parse_vmdk_descriptor('createType="streamOptimized"').create_type
        'streamOptimized'
    """
    descriptor = VmdkDescriptor()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        extent = _EXTENT_RE.match(line)
        if extent:
            descriptor.extents.append((extent.group(1).upper(), extent.group(2) or ""))
            continue
        pair = _KEY_VALUE_RE.match(line)
        if not pair:
            continue
        key, value = pair.group(1), pair.group(2)
        if key == "createType":
            descriptor.create_type = value
        elif key == "parentCID":
            descriptor.parent_cid = value.lower()
        elif key == "ddb.adapterType":
            descriptor.adapter_type = value
        elif key == "ddb.virtualHWVersion":
            descriptor.hw_version = value
    return descriptor


def inspect_header(data: bytes, declared: SourceFormat, report: CompatibilityReport) -> None:
    """
    Contrôle la signature et l'en-tête d'une image, sans exécuter qemu-img.

    Utilisable sur un extrait (pré-vol S3) : les champs situés hors de
    l'extrait sont simplement ignorés.

    Args:
        data: premiers octets de l'image (1 Mo recommandé).
        declared: format attendu (déduit de l'extension du fichier).
        report: rapport à enrichir (format, taille virtuelle, contrôles).
    """
    report.source_format = declared
    detected = sniff_format(data)

    if detected != declared.value:
        _report_signature_mismatch(detected, declared, data, report)
        return

    report.add(
        "format.signature", CheckLevel.OK,
        f"Signature {declared.value.upper()} valide (format réel conforme à l'extension).",
    )
    if declared == SourceFormat.QCOW2:
        _inspect_qcow2_header(data, report)
    else:
        _inspect_vmdk_sparse_header(data, report)


def _report_signature_mismatch(
    detected: Optional[str], declared: SourceFormat, data: bytes, report: CompatibilityReport
) -> None:
    """Explique pourquoi la signature ne correspond pas au format déclaré."""
    if declared == SourceFormat.VMDK and detected == "vmdk-descriptor":
        descriptor = parse_vmdk_descriptor(data[:_MAX_VMDK_DESCRIPTOR_BYTES].decode("utf-8", "replace"))
        report.vmdk_create_type = descriptor.create_type
        report.add(
            "vmdk.multi_file", CheckLevel.ERROR,
            f"VMDK « {descriptor.create_type or 'inconnu'} » : fichier descripteur seul, les "
            "données sont dans des fichiers séparés (-flat/-sNNN). Exportez le disque en "
            "fichier unique (export OVF/OVA → streamOptimized, ou "
            "`vmware-vdiskmanager -r src.vmdk -t 0 dst.vmdk`).",
        )
    elif declared == SourceFormat.VMDK and detected is None:
        report.add(
            "vmdk.flat_extent", CheckLevel.ERROR,
            "Fichier .vmdk sans en-tête VMDK : probablement un extent de données brutes "
            "(« -flat.vmdk » d'un datastore ESXi). Exportez la VM en OVF/OVA, ou convertissez "
            "localement (`qemu-img convert -f raw -O qcow2 disque-flat.vmdk disque.qcow2`) "
            "puis migrez le .qcow2.",
        )
    elif declared == SourceFormat.VMDK and detected == "vmdk-cowd":
        report.add(
            "vmdk.delta", CheckLevel.ERROR,
            "VMDK delta de snapshot ESX (vmfsSparse) : consolidez les snapshots puis "
            "exportez le disque complet.",
        )
    else:
        found = detected.upper() if detected in ("vmdk", "qcow2") else (detected or "inconnu / raw")
        report.add(
            "format.signature", CheckLevel.ERROR,
            f"Le contenu du fichier ({found}) ne correspond pas à l'extension "
            f".{declared.value} : renommez le fichier ou convertissez-le.",
        )


def _inspect_qcow2_header(data: bytes, report: CompatibilityReport) -> None:
    """Contrôles de l'en-tête QCOW2 (version, backing file, chiffrement, features)."""
    if len(data) < 72:
        report.add("qcow2.header", CheckLevel.ERROR, "En-tête QCOW2 tronqué.")
        return
    (_, version, backing_offset, _, cluster_bits, size, crypt_method,
     _, _, _, _, nb_snapshots, _) = struct.unpack_from(">4sIQIIQIIQQIIQ", data, 0)
    incompatible = 0
    if version >= 3 and len(data) >= 80:
        (incompatible,) = struct.unpack_from(">Q", data, 72)

    report.qcow2_version = version
    report.virtual_size_bytes = size

    blocking = [
        (version not in (2, 3), "qcow2.version", f"Version QCOW2 {version} non supportée (2 ou 3 attendue)."),
        (backing_offset != 0, "qcow2.backing_file",
         "Image QCOW2 dépendante d'un fichier de base (backing file / snapshot externe) : "
         "aplatissez-la au préalable (`qemu-img convert -O qcow2 src.qcow2 flat.qcow2`)."),
        (crypt_method != 0, "qcow2.encryption",
         "Image QCOW2 chiffrée : déchiffrez-la avant migration (non supporté par Glance)."),
        (bool(incompatible & _QCOW2_INCOMPAT_DATA_FILE), "qcow2.data_file",
         "Image QCOW2 avec data-file externe : les données ne sont pas dans le fichier."),
        (bool(incompatible & _QCOW2_INCOMPAT_CORRUPT), "qcow2.corrupt",
         "Image QCOW2 marquée corrompue : réparez-la (`qemu-img check -r all`)."),
        (bool(incompatible & ~_QCOW2_INCOMPAT_KNOWN), "qcow2.features",
         "Fonctionnalités QCOW2 incompatibles inconnues : image produite par un qemu trop récent."),
        (not 9 <= cluster_bits <= 21, "qcow2.cluster_size", f"Taille de cluster invalide (2^{cluster_bits})."),
        (size == 0, "disk.virtual_size", "Taille virtuelle nulle."),
    ]
    for failed, code, message in blocking:
        if failed:
            report.add(code, CheckLevel.ERROR, message)

    if incompatible & _QCOW2_INCOMPAT_DIRTY:
        report.add("qcow2.dirty", CheckLevel.WARNING,
                   "Image QCOW2 non fermée proprement (dirty) : la cohérence sera vérifiée par qemu-img check.")
    if nb_snapshots:
        report.add("qcow2.snapshots", CheckLevel.WARNING,
                   f"{nb_snapshots} snapshot(s) interne(s) ignoré(s) : seul l'état courant du disque est migré.")
    if not report.errors:
        report.add("qcow2.header", CheckLevel.OK,
                   f"En-tête QCOW2 v{version} autonome (ni backing file, ni chiffrement), "
                   f"taille virtuelle {_fmt_gib(size)}.")


def _inspect_vmdk_sparse_header(data: bytes, report: CompatibilityReport) -> None:
    """Contrôles de l'en-tête VMDK sparse (KDMV) et de son descripteur embarqué."""
    if len(data) < 44:
        report.add("vmdk.header", CheckLevel.ERROR, "En-tête VMDK tronqué.")
        return
    _, version, _, capacity, _, desc_offset, desc_size = struct.unpack_from("<4sIIQQQQ", data, 0)
    report.virtual_size_bytes = capacity * SECTOR_SIZE

    if version not in (1, 2, 3):
        report.add("vmdk.version", CheckLevel.ERROR, f"Version VMDK sparse {version} non supportée.")
    if capacity == 0:
        report.add("disk.virtual_size", CheckLevel.ERROR, "Taille virtuelle nulle.")

    if desc_offset == 0 or desc_size == 0:
        # Pas de descripteur embarqué : qemu traite le fichier comme monolithicSparse.
        report.vmdk_create_type = report.vmdk_create_type or "monolithicSparse"
    else:
        start, end = desc_offset * SECTOR_SIZE, (desc_offset + desc_size) * SECTOR_SIZE
        if end - start > _MAX_VMDK_DESCRIPTOR_BYTES:
            report.add("vmdk.descriptor", CheckLevel.ERROR, "Descripteur VMDK anormalement volumineux.")
        elif end <= len(data):
            text = data[start:end].split(b"\0", 1)[0].decode("utf-8", "replace")
            _check_vmdk_descriptor(parse_vmdk_descriptor(text), report)

    if not report.errors:
        report.add("vmdk.header", CheckLevel.OK,
                   f"VMDK {report.vmdk_create_type or 'sparse'} autonome, "
                   f"taille virtuelle {_fmt_gib(report.virtual_size_bytes)}.")


def _check_vmdk_descriptor(descriptor: VmdkDescriptor, report: CompatibilityReport) -> None:
    """Valide sous-format, parent et extents d'un descripteur VMDK embarqué."""
    report.vmdk_create_type = descriptor.create_type
    report.vmdk_adapter_type = descriptor.adapter_type
    create_type = descriptor.create_type or ""

    if create_type in _VMDK_DELTA_CREATE_TYPES or (
        descriptor.parent_cid and descriptor.parent_cid != _VMDK_NO_PARENT_CID
    ):
        report.add("vmdk.delta", CheckLevel.ERROR,
                   "VMDK delta de snapshot (dépend d'un disque parent) : consolidez les "
                   "snapshots dans vSphere puis exportez le disque complet.")
    elif create_type not in SUPPORTED_VMDK_CREATE_TYPES:
        report.add("vmdk.create_type", CheckLevel.ERROR,
                   f"Sous-format VMDK « {create_type or 'inconnu'} » non supporté : "
                   f"formats acceptés {sorted(SUPPORTED_VMDK_CREATE_TYPES)}.")

    sparse_extents = [e for e in descriptor.extents if e[0] == "SPARSE"]
    if len(descriptor.extents) != 1 or len(sparse_extents) != 1:
        report.add("vmdk.extents", CheckLevel.ERROR,
                   f"Le VMDK référence {len(descriptor.extents)} extent(s) : un unique extent "
                   "SPARSE embarqué est requis (pas de fichier externe).")
    elif "/" in sparse_extents[0][1] or "\\" in sparse_extents[0][1]:
        report.add("vmdk.extents", CheckLevel.ERROR,
                   "Extent VMDK référençant un chemin externe : refusé (sécurité).")


# ──────────────────────────────────────────────
#  2. qemu-img (info / check / compare / dd)
# ──────────────────────────────────────────────

def run_qemu_img(
    args: list[str], timeout: int, limit_resources: bool = True, limit_cpu: bool = True,
) -> subprocess.CompletedProcess:
    """
    Exécute qemu-img, borné en CPU/mémoire via `prlimit` pour les commandes
    d'inspection d'un fichier non fiable (même garde-fou que Glance).

    Args:
        args: arguments de qemu-img (sans le binaire).
        timeout: délai max (temps réel) en secondes.
        limit_resources: applique `QEMU_INSPECT_MEMORY_MB` (et la limite CPU).
        limit_cpu: applique `QEMU_INSPECT_CPU_SECONDS` ; à désactiver pour les
            commandes dont la durée croît avec la taille du disque (check).

    Returns:
        Le `CompletedProcess` (stdout/stderr texte), quel que soit le code retour.

    Raises:
        QemuImgError: qemu-img introuvable ou délai dépassé.
    """
    cmd = ["qemu-img", *args]
    if limit_resources and shutil.which("prlimit"):
        limits = [f"--as={settings.qemu_inspect_memory_mb * 1024 * 1024}"]
        if limit_cpu:
            limits.append(f"--cpu={settings.qemu_inspect_cpu_seconds}")
        cmd = ["prlimit", *limits, "--", *cmd]
    logger.debug(f"Exécution : {' '.join(cmd)}")
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise QemuImgError("qemu-img introuvable : installer qemu-utils.") from exc
    except subprocess.TimeoutExpired as exc:
        raise QemuImgError(f"qemu-img {args[0]} a dépassé le délai de {timeout} s.") from exc


def qemu_img_info(path: str, fmt: str) -> dict:
    """
    `qemu-img info` au format JSON, avec format imposé (pas de détection auto).

    Raises:
        QemuImgError: échec de lecture de l'image.
    """
    result = run_qemu_img(["info", "-f", fmt, "--output=json", path], timeout=120)
    if result.returncode != 0:
        raise QemuImgError(f"qemu-img info a échoué : {result.stderr.strip()}")
    return json.loads(result.stdout)


def inspect_with_qemu(path: str, fmt: SourceFormat, report: CompatibilityReport) -> dict:
    """
    Contrôle une image avec qemu-img info + check (après `inspect_header`).

    Args:
        path: image locale.
        fmt: format (imposé à qemu-img).
        report: rapport à enrichir.

    Returns:
        La sortie JSON de `qemu-img info`.

    Raises:
        QemuImgError: qemu-img n'a pas pu lire l'image.
    """
    info = qemu_img_info(path, fmt.value)
    _check_qemu_info(info, fmt, report)
    _check_qemu_consistency(path, fmt.value, report, code=f"{fmt.value}.check")
    return info


def _check_qemu_info(info: dict, fmt: SourceFormat, report: CompatibilityReport) -> None:
    """Recoupe la vue de qemu-img avec l'analyse d'en-tête."""
    specific = (info.get("format-specific") or {}).get("data") or {}
    virtual_size = int(info.get("virtual-size") or 0)

    if info.get("backing-filename") or specific.get("data-file"):
        report.add("qemu.external_files", CheckLevel.ERROR,
                   "qemu-img signale un fichier externe (backing/data-file) : refusé.")
    if info.get("encrypted"):
        report.add("qemu.encryption", CheckLevel.ERROR, "Image chiffrée : non supportée.")
    if report.virtual_size_bytes and virtual_size != report.virtual_size_bytes:
        report.add("disk.virtual_size", CheckLevel.ERROR,
                   f"Taille virtuelle incohérente (en-tête {report.virtual_size_bytes} o, "
                   f"qemu-img {virtual_size} o) : image altérée.")
    if fmt == SourceFormat.VMDK:
        extents = specific.get("extents") or []
        if specific.get("create-type") not in SUPPORTED_VMDK_CREATE_TYPES or len(extents) != 1:
            report.add("vmdk.create_type", CheckLevel.ERROR,
                       f"VMDK « {specific.get('create-type')} » à {len(extents)} extent(s) : non supporté.")
    report.virtual_size_bytes = virtual_size
    if virtual_size % SECTOR_SIZE:
        report.add("disk.alignment", CheckLevel.WARNING,
                   "Taille virtuelle non multiple de 512 octets : elle sera arrondie par Nova.")


def _check_qemu_consistency(path: str, fmt: str, report: CompatibilityReport, code: str) -> None:
    """`qemu-img check` : corruption bloquante, fuites de clusters tolérées."""
    result = run_qemu_img(["check", "-f", fmt, "--output=json", path], timeout=3600, limit_cpu=False)
    if result.returncode == 63:
        report.add(code, CheckLevel.INFO, f"qemu-img check non supporté pour {fmt}.")
        return
    try:
        outcome = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        outcome = {}
    if result.returncode == 1 or not outcome:
        report.add(code, CheckLevel.ERROR, f"Vérification qemu-img impossible : {result.stderr.strip()[:300]}")
        return

    corruptions = int(outcome.get("corruptions", 0)) + int(outcome.get("check-errors", 0))
    leaks = int(outcome.get("leaks", 0))
    if corruptions:
        report.add(code, CheckLevel.ERROR,
                   f"Image corrompue ({corruptions} erreur(s) de métadonnées) : migration refusée.")
    elif leaks:
        report.add(code, CheckLevel.WARNING,
                   f"{leaks} cluster(s) orphelin(s) (fuite sans impact sur les données).")
    else:
        report.add(code, CheckLevel.OK, "Cohérence des métadonnées vérifiée (qemu-img check).")


def check_converted_image(qcow2_path: str, expected_virtual_size: int, report: CompatibilityReport) -> int:
    """
    Valide le QCOW2 produit : format, autonomie, taille virtuelle, cohérence.

    Args:
        qcow2_path: QCOW2 généré par la conversion.
        expected_virtual_size: taille virtuelle de la source (octets).
        report: rapport à enrichir.

    Returns:
        La taille virtuelle du QCOW2 (octets).
    """
    info = qemu_img_info(qcow2_path, SourceFormat.QCOW2.value)
    virtual_size = int(info.get("virtual-size") or 0)
    if info.get("format") != "qcow2" or info.get("backing-filename"):
        report.add("output.format", CheckLevel.ERROR, "Le fichier produit n'est pas un QCOW2 autonome.")
    elif expected_virtual_size and virtual_size != expected_virtual_size:
        report.add("output.virtual_size", CheckLevel.ERROR,
                   f"Taille virtuelle du QCOW2 ({virtual_size} o) différente de la source "
                   f"({expected_virtual_size} o).")
    else:
        report.add("output.format", CheckLevel.OK,
                   f"QCOW2 autonome, taille virtuelle {_fmt_gib(virtual_size)} identique à la source.")
    _check_qemu_consistency(qcow2_path, "qcow2", report, code="output.check")
    return virtual_size


def compare_images(source_path: str, source_format: SourceFormat, qcow2_path: str) -> bool:
    """
    Compare bit à bit le contenu de la source et du QCOW2 (`qemu-img compare`).

    Returns:
        True si le contenu visible par la VM est identique.

    Raises:
        QemuImgError: la comparaison n'a pas pu être menée.
    """
    result = run_qemu_img(
        ["compare", "-f", source_format.value, "-F", "qcow2", source_path, qcow2_path],
        timeout=4 * 3600, limit_resources=False,
    )
    if result.returncode in (0, 1):
        return result.returncode == 0
    raise QemuImgError(f"qemu-img compare a échoué : {result.stderr.strip()}")


def read_disk_head(qcow2_path: str, sectors: int = DISK_HEAD_SECTORS) -> bytes:
    """
    Lit les premiers secteurs *virtuels* d'un QCOW2 (MBR + GPT) via `qemu-img dd`.

    Raises:
        QemuImgError: lecture impossible.
    """
    out_path = f"{qcow2_path}.head"
    try:
        result = run_qemu_img(
            ["dd", "-f", "qcow2", "-O", "raw", f"bs={SECTOR_SIZE}", f"count={sectors}",
             f"if={qcow2_path}", f"of={out_path}"],
            timeout=120,
        )
        if result.returncode != 0:
            raise QemuImgError(f"qemu-img dd a échoué : {result.stderr.strip()}")
        with open(out_path, "rb") as handle:
            return handle.read()
    finally:
        if os.path.exists(out_path):
            os.remove(out_path)


# ──────────────────────────────────────────────
#  3. Table de partitions, firmware, redimensionnement
# ──────────────────────────────────────────────

@dataclass
class PartitionLayout:
    """
    Résumé de la table de partitions d'un disque.

    Attributes:
        table: "mbr", "gpt" ou "none".
        min_disk_bytes: taille minimale contenant toutes les partitions (et la
            zone GPT de secours) ; None si indéterminable.
        has_esp: présence d'une partition système EFI.
        has_bios_boot: présence d'une partition « BIOS boot » (GRUB sur GPT).
        has_active: partition MBR marquée active (amorçable BIOS).
    """
    table: str = "none"
    min_disk_bytes: Optional[int] = None
    has_esp: bool = False
    has_bios_boot: bool = False
    has_active: bool = False


def parse_partition_layout(head: bytes) -> PartitionLayout:
    """
    Analyse MBR / GPT à partir des premiers secteurs du disque.

    Args:
        head: au moins 512 octets (34 secteurs pour lire les entrées GPT).

    Returns:
        Le `PartitionLayout` correspondant.
    """
    if len(head) < SECTOR_SIZE or head[510:512] != b"\x55\xaa":
        return PartitionLayout()

    layout = PartitionLayout(table="mbr")
    ends, types = [], []
    for index in range(4):
        entry = head[446 + 16 * index: 462 + 16 * index]
        status, part_type = entry[0], entry[4]
        start, count = struct.unpack_from("<II", entry, 8)
        if part_type == 0:
            continue
        types.append(part_type)
        layout.has_active |= status == 0x80
        ends.append((start + count) * SECTOR_SIZE)

    if _MBR_TYPE_GPT_PROTECTIVE in types:
        return _parse_gpt(head)
    layout.has_esp = _MBR_TYPE_EFI in types
    layout.min_disk_bytes = max(ends) if ends else None
    return layout


def _parse_gpt(head: bytes) -> PartitionLayout:
    """Analyse l'en-tête et les entrées GPT (LBA 1 et suivants)."""
    layout = PartitionLayout(table="gpt")
    if len(head) < 2 * SECTOR_SIZE or head[512:520] != b"EFI PART":
        return layout
    entries_lba, num_entries, entry_size = struct.unpack_from("<QII", head, 512 + 72)
    if entry_size < 128:
        return layout

    last_lba = 0
    start = entries_lba * SECTOR_SIZE
    complete = start + num_entries * entry_size <= len(head)
    for index in range(num_entries):
        offset = start + index * entry_size
        if offset + 128 > len(head):
            break
        type_guid = head[offset:offset + 16]
        if type_guid == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", head, offset + 32)
        last_lba = max(last_lba, last)
        layout.has_esp |= type_guid == _GPT_ESP_GUID
        layout.has_bios_boot |= type_guid == _GPT_BIOS_BOOT_GUID
    if complete:
        layout.min_disk_bytes = (last_lba + 1 + _GPT_BACKUP_SECTORS) * SECTOR_SIZE
    return layout


def detect_firmware(layout: PartitionLayout) -> FirmwareType:
    """
    Déduit le firmware attendu par le système invité.

    UEFI si une partition système EFI est présente sans moyen d'amorçage BIOS
    (partition « BIOS boot » sur GPT, partition active sur MBR) ; BIOS sinon.
    """
    if layout.has_esp and not (layout.has_bios_boot or layout.has_active):
        return FirmwareType.UEFI
    return FirmwareType.BIOS


def analyze_boot(
    layout: PartitionLayout,
    requested: FirmwareType,
    os_type: OSType,
    disk_bus: DiskBus,
    report: CompatibilityReport,
) -> FirmwareType:
    """
    Contrôles d'amorçage sur OVHcloud (KVM) et choix du firmware effectif.

    Args:
        layout: table de partitions de l'image convertie.
        requested: firmware demandé (AUTO = détection).
        os_type: OS invité.
        disk_bus: bus disque choisi pour l'image.
        report: rapport à enrichir.

    Returns:
        Le firmware à déclarer dans Glance (BIOS ou UEFI).
    """
    detected = detect_firmware(layout)
    report.partition_table = layout.table
    report.detected_firmware = detected

    if layout.table == "none":
        report.add("boot.partition_table", CheckLevel.WARNING,
                   "Aucune table de partitions détectée : disque de données ou système non "
                   "amorçable — l'instance risque de ne pas démarrer sur ce disque.")
    else:
        report.add("boot.partition_table", CheckLevel.OK,
                   f"Table de partitions {layout.table.upper()} détectée, firmware {detected.value.upper()}.")

    resolved = detected if requested == FirmwareType.AUTO else requested
    blocking = _firmware_blocker(layout, resolved)
    if blocking:
        report.add("boot.firmware", CheckLevel.ERROR, blocking)
    elif requested != FirmwareType.AUTO and requested != detected and layout.table != "none":
        report.add("boot.firmware", CheckLevel.WARNING,
                   f"Firmware forcé à {requested.value.upper()} alors que le disque semble "
                   f"{detected.value.upper()} : risque d'échec de démarrage.")
    if resolved == FirmwareType.UEFI:
        report.add("boot.uefi", CheckLevel.INFO,
                   "Démarrage UEFI : propriétés Glance hw_firmware_type=uefi et hw_machine_type=q35 appliquées.")

    _check_guest_drivers(os_type, disk_bus, report)
    return resolved


def _firmware_blocker(layout: PartitionLayout, firmware: FirmwareType) -> Optional[str]:
    """
    Message bloquant si le firmware retenu ne peut pas démarrer ce disque.

    - UEFI sans partition système EFI : aucun chargeur UEFI (écran TianoCore figé) ;
    - BIOS sur un disque GPT avec ESP mais sans partition « BIOS boot » : aucun
      chargeur BIOS.
    """
    if layout.table == "none":
        return None
    if firmware == FirmwareType.UEFI and not layout.has_esp:
        return (f"Démarrage UEFI impossible : disque {layout.table.upper()} sans partition système EFI "
                "(l'instance resterait bloquée sur l'écran TianoCore). Choisissez le firmware BIOS.")
    if firmware == FirmwareType.BIOS and layout.table == "gpt" and layout.has_esp and not layout.has_bios_boot:
        return ("Démarrage BIOS impossible : disque GPT avec partition EFI mais sans partition "
                "« BIOS boot ». Choisissez le firmware UEFI.")
    return None


def _check_guest_drivers(os_type: OSType, disk_bus: DiskBus, report: CompatibilityReport) -> None:
    """Rappels pilotes VirtIO selon l'OS et le bus disque retenu."""
    if os_type == OSType.WINDOWS and disk_bus != DiskBus.IDE:
        report.add("guest.virtio_windows", CheckLevel.WARNING,
                   "Windows + bus VirtIO : les pilotes VirtIO (vioscsi/viostor, NetKVM) doivent "
                   "être installés AVANT l'export, sinon écran bleu INACCESSIBLE_BOOT_DEVICE. "
                   "À défaut, choisissez le bus « ide ».")
    elif os_type == OSType.LINUX:
        report.add("guest.virtio_linux", CheckLevel.INFO,
                   "Linux : vérifiez que l'initramfs inclut virtio_scsi/virtio_blk/virtio_net "
                   "(ex. `dracut -f --add-drivers \"virtio_scsi virtio_blk virtio_net\"` sur RHEL) "
                   "et désinstallez VMware Tools au profit de qemu-guest-agent.")


def plan_min_disk(
    virtual_size: int, requested_gb: int, layout: PartitionLayout, report: CompatibilityReport
) -> tuple[int, bool]:
    """
    Détermine le `min_disk` Glance et si une réduction de taille virtuelle est sûre.

    Une réduction (`qemu-img resize --shrink`) n'est acceptée que si toutes les
    partitions (et la zone GPT de secours) tiennent dans la taille cible : sinon
    des données seraient tronquées et l'instance ne démarrerait pas.

    Args:
        virtual_size: taille virtuelle de l'image (octets).
        requested_gb: disque cible demandé (0 = taille de l'image).
        layout: table de partitions de l'image.
        report: rapport à enrichir.

    Returns:
        (min_disk_gb à déclarer, True si l'image doit être réduite à min_disk_gb).
    """
    required_gb = max(1, math.ceil(virtual_size / GIB))
    if requested_gb <= 0 or requested_gb * GIB >= virtual_size:
        return (max(requested_gb, required_gb), False)

    target = requested_gb * GIB
    if layout.min_disk_bytes is None:
        report.add("resize.unsafe", CheckLevel.WARNING,
                   f"Réduction à {requested_gb} Go ignorée : partitions non analysables. "
                   f"Disque minimal conservé : {required_gb} Go.")
        return (required_gb, False)
    if layout.min_disk_bytes > target:
        needed = math.ceil(layout.min_disk_bytes / GIB)
        report.add("resize.too_small", CheckLevel.WARNING,
                   f"Réduction à {requested_gb} Go ignorée : les partitions occupent jusqu'à "
                   f"{_fmt_gib(layout.min_disk_bytes)} (≥ {needed} Go requis). "
                   f"Disque minimal conservé : {required_gb} Go.")
        return (required_gb, False)

    report.add("resize.safe", CheckLevel.OK,
               f"Réduction {required_gb} Go → {requested_gb} Go sûre : toutes les partitions "
               "tiennent dans la taille cible.")
    if layout.table == "gpt":
        report.add("resize.gpt_backup", CheckLevel.INFO,
                   "GPT : la table de secours (fin de disque) sera régénérée au premier démarrage "
                   "(growpart/cloud-init) ou via `sgdisk -e`.")
    return (requested_gb, True)

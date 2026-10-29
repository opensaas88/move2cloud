"""
Extraction des archives de VM — **OVA** (VMware) et **vzdump VMA** (Proxmox VE).

Une archive contient une VM complète ; seul son **disque de démarrage** est
extrait puis confié au pipeline de conversion habituel (contrôles qemu-img,
conversion QCOW2, import Glance). Les informations de la VM (OS, firmware,
RAM, vCPU, contrôleur, autres disques) sont exposées dans un `ArchiveSummary`
et servent de garde-fous de compatibilité.

OVA (spécification DMTF OVF, archive tar non compressée) :
  - le descripteur `.ovf` (XML) est le premier fichier, le manifeste `.mf`
    (empreintes SHA-1/256/512) le suivant, puis les disques (VMDK
    streamOptimized, éventuellement compressés gzip — `ovf:compression`) ;
  - chaque membre est validé (fichier régulier, sans chemin ni lien) avant
    lecture ; les empreintes du manifeste sont vérifiées pendant l'extraction.

vzdump VMA (format Proxmox, `vma_spec.txt`) — lu en pur Python, sans l'outil
`vma` de Proxmox :
  - flux éventuellement compressé (zstd, gzip, lzo) décompressé à la volée ;
  - en-tête : magic `VMA\\0`, UUID, MD5 de l'en-tête, table de blobs contenant
    la configuration (`qemu-server.conf`) et la liste des périphériques ;
  - extents : en-tête de 512 octets (magic `VMAE`, MD5 de l'extent) suivi de
    blocs de 4 Kio ; chaque `blockinfo` décrit un cluster de 64 Kio (masque
    des blocs présents, n° de périphérique, n° de cluster). Les blocs absents
    sont nuls → le disque extrait est écrit en fichier creux (sparse).

Example:
    >>> report = CompatibilityReport()
    >>> disk = extract_archive("/tmp/w/web.ova", "web.ova", SourceFormat.OVA, "/tmp/w", report)
    >>> disk.format, disk.summary.firmware
    (<SourceFormat.VMDK: 'vmdk'>, <FirmwareType.UEFI: 'uefi'>)
"""

import contextlib
import gzip
import hashlib
import logging
import os
import re
import shutil
import struct
import subprocess
import tarfile
import zlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import BinaryIO, Iterator, Optional
from xml.etree import ElementTree

from app.models.schemas import (
    ArchiveSummary,
    CheckLevel,
    CompatibilityReport,
    FirmwareType,
    OSType,
    SourceFormat,
    source_format_from_filename,
)

logger = logging.getLogger(__name__)

_COPY_CHUNK = 8 * 1024 * 1024
# Taille max des fichiers texte d'une archive (descripteur OVF, manifeste).
_MAX_TEXT_MEMBER_BYTES = 16 * 1024 * 1024


class ArchiveError(RuntimeError):
    """Archive illisible, corrompue ou non conforme (cause bloquante)."""


@dataclass
class ExtractedDisk:
    """
    Disque de démarrage extrait d'une archive.

    Attributes:
        path: fichier extrait (dans le répertoire de travail).
        format: format du disque extrait (VMDK / QCOW2 pour une OVA, RAW pour vzdump).
        summary: informations de la VM source.
    """
    path: str
    format: SourceFormat
    summary: ArchiveSummary


# ══════════════════════════════════════════════
#  Utilitaires communs
# ══════════════════════════════════════════════

def _local(tag: str) -> str:
    """Nom local d'une balise ou d'un attribut XML (sans espace de noms)."""
    return tag.rsplit("}", 1)[-1]


def _attr(element, name: str) -> Optional[str]:
    """Valeur d'un attribut XML par nom local, quel que soit son espace de noms."""
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return None


def _child_text(element, name: str) -> Optional[str]:
    """Texte du premier enfant direct de nom local `name`."""
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return None


def _safe_basename(name: str) -> str:
    """Nom de fichier sûr pour l'écriture dans le répertoire de travail."""
    cleaned = re.sub(r"[^\w.+-]", "_", PurePosixPath(name).name)
    if not cleaned or cleaned.startswith("."):
        cleaned = f"disk{cleaned}"
    return cleaned


def _os_family(text: Optional[str]) -> Optional[OSType]:
    """Famille d'OS (linux / windows) déduite d'un libellé libre."""
    if not text:
        return None
    lowered = text.lower()
    if lowered.startswith("win") or "windows" in lowered or re.match(r"^w(2k|xp|vista)", lowered):
        return OSType.WINDOWS
    if re.match(r"^l2[46]$", lowered) or any(
        k in lowered for k in ("linux", "ubuntu", "debian", "centos", "rhel", "suse", "fedora",
                               "oracle", "alma", "rocky", "photon", "coreos")
    ):
        return OSType.LINUX
    return None


# ══════════════════════════════════════════════
#  OVA / OVF
# ══════════════════════════════════════════════

_OVF_CAPACITY_UNITS_RE = re.compile(r"byte\s*\*\s*2\s*\^\s*(\d+)", re.I)
_MANIFEST_LINE_RE = re.compile(r"^(SHA1|SHA256|SHA512)\s*\((.+)\)\s*=\s*([0-9a-fA-F]+)\s*$")
_RESOURCE_CPU, _RESOURCE_MEMORY, _RESOURCE_DISK = "3", "4", "17"


@dataclass
class OvfDisk:
    """Disque déclaré par un descripteur OVF."""
    disk_id: str
    href: str
    capacity_bytes: Optional[int] = None
    file_size: Optional[int] = None
    compression: Optional[str] = None
    chunked: bool = False
    controller: Optional[str] = None


@dataclass
class OvfDescriptor:
    """Contenu utile d'un descripteur OVF."""
    disks: list[OvfDisk] = field(default_factory=list)  # ordre matériel (disque de boot en tête)
    vm_name: Optional[str] = None
    guest_os: Optional[str] = None
    firmware: Optional[FirmwareType] = None
    memory_mb: Optional[int] = None
    cpus: Optional[int] = None


def _capacity_bytes(value: Optional[str], units: Optional[str]) -> Optional[int]:
    """Capacité OVF (`ovf:capacity` × `ovf:capacityAllocationUnits`) en octets."""
    if not value or not value.isdigit():
        return None
    match = _OVF_CAPACITY_UNITS_RE.search(units or "")
    return int(value) * (2 ** int(match.group(1)) if match else 1)


def parse_ovf(xml_text: str) -> OvfDescriptor:
    """
    Analyse un descripteur OVF (1.x / 2.x).

    Les déclarations DOCTYPE / ENTITY sont refusées (XXE, « billion laughs »).

    Args:
        xml_text: contenu XML du `.ovf`.

    Returns:
        Un `OvfDescriptor` (disques dans l'ordre matériel, OS, firmware, RAM, vCPU).

    Raises:
        ArchiveError: XML invalide ou interdit.
    """
    if re.search(r"<!(DOCTYPE|ENTITY)", xml_text, re.I):
        raise ArchiveError("Descripteur OVF refusé : déclarations DOCTYPE/ENTITY interdites.")
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as exc:
        raise ArchiveError(f"Descripteur OVF invalide : {exc}") from exc

    files = {}
    for element in root.iter():
        if _local(element.tag) == "File":
            files[_attr(element, "id")] = element

    disks_by_id: dict[str, OvfDisk] = {}
    for element in root.iter():
        if _local(element.tag) != "Disk":
            continue
        file_el = files.get(_attr(element, "fileRef"))
        if file_el is None:
            continue  # disque vide (créé à l'import) : rien à migrer
        size = _attr(file_el, "size")
        disks_by_id[_attr(element, "diskId")] = OvfDisk(
            disk_id=_attr(element, "diskId"),
            href=_attr(file_el, "href") or "",
            capacity_bytes=_capacity_bytes(_attr(element, "capacity"),
                                           _attr(element, "capacityAllocationUnits")),
            file_size=int(size) if size and size.isdigit() else None,
            compression=_attr(file_el, "compression"),
            chunked=_attr(file_el, "chunkSize") is not None,
        )

    descriptor = OvfDescriptor()
    _parse_virtual_system(root, descriptor, disks_by_id)
    # Disques non référencés par le matériel : ajoutés à la suite.
    seen = {d.disk_id for d in descriptor.disks}
    descriptor.disks += [d for d_id, d in disks_by_id.items() if d_id not in seen]
    return descriptor


def _parse_virtual_system(root, descriptor: OvfDescriptor, disks_by_id: dict) -> None:
    """Lit OS, firmware, RAM, vCPU et ordre des disques de la VirtualSystem."""
    items = [e for e in root.iter() if _local(e.tag) in ("Item", "StorageItem")]
    controllers = {_child_text(i, "InstanceID"): (_child_text(i, "ResourceSubType") or "").strip()
                   for i in items if _child_text(i, "ResourceType") in ("5", "6", "20")}
    for element in root.iter():
        name = _local(element.tag)
        if name == "VirtualSystem" and descriptor.vm_name is None:
            descriptor.vm_name = _child_text(element, "Name") or _attr(element, "id")
        elif name == "OperatingSystemSection":
            descriptor.guest_os = _attr(element, "osType") or _child_text(element, "Description")
        elif name == "Config" and _attr(element, "key") == "firmware":
            descriptor.firmware = FirmwareType.UEFI if _attr(element, "value") == "efi" else FirmwareType.BIOS

    for item in items:
        resource = _child_text(item, "ResourceType")
        quantity = _child_text(item, "VirtualQuantity")
        if resource == _RESOURCE_CPU and quantity and quantity.isdigit():
            descriptor.cpus = int(quantity)
        elif resource == _RESOURCE_MEMORY and quantity and quantity.isdigit():
            units = _OVF_CAPACITY_UNITS_RE.search(_child_text(item, "AllocationUnits") or "")
            factor = 2 ** int(units.group(1)) if units else 1024 * 1024
            descriptor.memory_mb = int(quantity) * factor // (1024 * 1024)
        elif resource == _RESOURCE_DISK:
            host = _child_text(item, "HostResource") or ""
            disk = disks_by_id.get(host.rstrip("/").rsplit("/", 1)[-1])
            if disk and disk not in descriptor.disks:
                disk.controller = controllers.get(_child_text(item, "Parent")) or None
                descriptor.disks.append(disk)


def parse_manifest(text: str) -> dict[str, tuple[str, str]]:
    """
    Analyse un manifeste OVF (`SHA256(fichier)= empreinte`).

    Returns:
        {nom de fichier: (algorithme hashlib, empreinte hexadécimale minuscule)}.
    """
    entries = {}
    for line in text.splitlines():
        match = _MANIFEST_LINE_RE.match(line.strip())
        if match:
            entries[match.group(2).strip()] = (match.group(1).lower(), match.group(3).lower())
    return entries


def _normalized_member_name(member: tarfile.TarInfo) -> str:
    """
    Nom validé d'un membre d'OVA : fichier régulier à la racine de l'archive.

    Raises:
        ArchiveError: lien, périphérique, répertoire ou chemin (absolu, `..`, sous-dossier).
    """
    name = member.name[2:] if member.name.startswith("./") else member.name
    if not member.isfile():
        raise ArchiveError(f"Membre d'archive refusé (lien, répertoire ou périphérique) : {member.name!r}.")
    if not name or name.startswith("/") or "/" in name or "\\" in name or name in (".", ".."):
        raise ArchiveError(f"Membre d'archive refusé (chemin non autorisé) : {member.name!r}.")
    return name


def _summary_from_ovf(descriptor: OvfDescriptor, boot: Optional[OvfDisk]) -> ArchiveSummary:
    """Construit le résumé d'archive à partir du descripteur OVF."""
    return ArchiveSummary(
        format=SourceFormat.OVA,
        vm_name=descriptor.vm_name,
        guest_os=descriptor.guest_os,
        os_type=_os_family(descriptor.guest_os),
        firmware=descriptor.firmware,
        memory_mb=descriptor.memory_mb,
        cpus=descriptor.cpus,
        boot_disk=boot.href if boot else None,
        boot_disk_size_bytes=boot.capacity_bytes if boot else None,
        controller=boot.controller if boot else None,
        other_disks=[d.href for d in descriptor.disks if d is not boot],
    )


def _check_ovf_disk(disk: Optional[OvfDisk], report: CompatibilityReport) -> None:
    """Contrôles bloquants sur le disque de démarrage déclaré par l'OVF."""
    if disk is None:
        report.add("ova.disks", CheckLevel.ERROR, "Le descripteur OVF ne déclare aucun disque à migrer.")
        return
    if disk.chunked:
        report.add("ova.chunked", CheckLevel.ERROR,
                   "Disque OVA découpé en morceaux (ovf:chunkSize) : réexportez sans découpage.")
    if disk.compression not in (None, "", "gzip", "identity"):
        report.add("ova.compression", CheckLevel.ERROR,
                   f"Compression de disque OVF « {disk.compression} » non supportée (gzip uniquement).")
    try:
        disk_format = source_format_from_filename(disk.href)
    except ValueError:
        disk_format = None
    if disk_format not in (SourceFormat.VMDK, SourceFormat.QCOW2):
        report.add("ova.disk_format", CheckLevel.ERROR,
                   f"Disque OVA « {disk.href} » : format non supporté (VMDK ou QCOW2 attendu).")


def inspect_ova_head(data: bytes, report: CompatibilityReport) -> None:
    """
    Pré-vol d'une OVA sur ses premiers octets : archive tar, descripteur OVF en
    tête et, s'il est entièrement présent, analyse des disques déclarés.
    """
    if len(data) < 512 or data[257:262] != b"ustar":
        report.add("format.signature", CheckLevel.ERROR,
                   "Le fichier .ova n'est pas une archive tar (OVA invalide ou compressée).")
        return
    try:
        first = tarfile.TarInfo.frombuf(data[:512], "utf-8", "surrogateescape")
    except tarfile.TarError as exc:
        report.add("format.signature", CheckLevel.ERROR, f"En-tête tar invalide : {exc}")
        return
    report.add("format.signature", CheckLevel.OK, "Archive OVA (tar) valide.")
    if not first.name.lower().endswith(".ovf"):
        report.add("ova.descriptor_first", CheckLevel.WARNING,
                   f"Le premier fichier de l'OVA est « {first.name} » au lieu du descripteur .ovf "
                   "(non conforme OVF) : l'archive sera tout de même analysée.")
        return
    if 512 + first.size > len(data) or first.size > _MAX_TEXT_MEMBER_BYTES:
        return  # descripteur au-delà de la fenêtre de pré-vol : analysé après téléchargement
    try:
        descriptor = parse_ovf(data[512:512 + first.size].decode("utf-8", "replace"))
    except ArchiveError as exc:
        report.add("ova.descriptor", CheckLevel.ERROR, str(exc))
        return
    boot = descriptor.disks[0] if descriptor.disks else None
    _check_ovf_disk(boot, report)
    report.archive = _summary_from_ovf(descriptor, boot)
    if boot and boot.capacity_bytes:
        report.virtual_size_bytes = boot.capacity_bytes


def _copy_member(
    source: BinaryIO, dest_path: str, algo: Optional[str], gunzip: bool, max_bytes: Optional[int] = None,
) -> Optional[str]:
    """
    Copie un membre d'archive (avec décompression gzip éventuelle) en calculant
    l'empreinte des octets **stockés** (ceux référencés par le manifeste).

    Returns:
        L'empreinte hexadécimale si `algo` est fourni.
    """
    digest = hashlib.new(algo) if algo else None
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS) if gunzip else None
    written = 0
    with open(dest_path, "wb") as out:
        for chunk in iter(lambda: source.read(_COPY_CHUNK), b""):
            if digest:
                digest.update(chunk)
            data = inflater.decompress(chunk) if inflater else chunk
            written += len(data)
            if max_bytes is not None and written > max_bytes:
                raise ArchiveError("Disque décompressé plus volumineux que sa capacité déclarée.")
            out.write(data)
        if inflater:
            out.write(inflater.flush())
    return digest.hexdigest() if digest else None


def extract_ova(archive_path: str, work_dir: str, report: CompatibilityReport) -> ExtractedDisk:
    """
    Extrait le disque de démarrage d'une OVA en vérifiant le manifeste.

    Args:
        archive_path: archive .ova téléchargée.
        work_dir: répertoire de destination.
        report: rapport de compatibilité à enrichir.

    Returns:
        Le disque extrait (VMDK ou QCOW2) et le résumé de la VM.

    Raises:
        ArchiveError: archive non conforme, disque absent, empreinte invalide.
    """
    try:
        archive = tarfile.open(archive_path, mode="r:")
    except tarfile.TarError as exc:
        raise ArchiveError(f"Archive OVA illisible : {exc}") from exc

    with archive:
        members = {_normalized_member_name(m): m for m in archive.getmembers()}
        ovf_names = [n for n in members if n.lower().endswith(".ovf")]
        if len(ovf_names) != 1:
            raise ArchiveError(f"L'OVA doit contenir exactement un descripteur .ovf ({len(ovf_names)} trouvé(s)).")
        ovf_name = ovf_names[0]

        ovf_bytes = _read_text_member(archive, members[ovf_name])
        descriptor = parse_ovf(ovf_bytes.decode("utf-8", "replace"))
        boot = descriptor.disks[0] if descriptor.disks else None
        _check_ovf_disk(boot, report)
        summary = _summary_from_ovf(descriptor, boot)
        report.archive = summary
        if report.errors:
            raise ArchiveError("Descripteur OVF incompatible.")

        manifest = _load_manifest(archive, members, ovf_name, ovf_bytes, report)
        if boot.href not in members:
            raise ArchiveError(f"Disque « {boot.href} » déclaré par l'OVF absent de l'archive.")
        member = members[boot.href]
        if boot.file_size is not None and member.size != boot.file_size:
            raise ArchiveError(
                f"Taille du disque « {boot.href} » ({member.size} o) différente de l'OVF ({boot.file_size} o)."
            )

        disk_format = source_format_from_filename(boot.href)
        dest = os.path.join(work_dir, _safe_basename(boot.href))
        expected = manifest.get(boot.href)
        max_bytes = int(boot.capacity_bytes * 1.1) + 64 * 1024 * 1024 if boot.capacity_bytes else None
        digest = _copy_member(
            archive.extractfile(member), dest, expected[0] if expected else None,
            gunzip=boot.compression == "gzip", max_bytes=max_bytes,
        )

    if expected and digest != expected[1]:
        os.remove(dest)
        raise ArchiveError(f"Empreinte {expected[0].upper()} du disque « {boot.href} » différente du manifeste.")
    if expected:
        report.add("ova.manifest_disk", CheckLevel.OK,
                   f"Empreinte {expected[0].upper()} du disque « {boot.href} » conforme au manifeste.")
    _report_extraction(summary, report)
    return ExtractedDisk(path=dest, format=disk_format, summary=summary)


def _read_text_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    """Lit un petit membre texte (descripteur, manifeste) avec garde-fou de taille."""
    if member.size > _MAX_TEXT_MEMBER_BYTES:
        raise ArchiveError(f"Fichier « {member.name} » anormalement volumineux.")
    return archive.extractfile(member).read()


def _load_manifest(archive, members: dict, ovf_name: str, ovf_bytes: bytes,
                   report: CompatibilityReport) -> dict:
    """Charge le manifeste (.mf) et vérifie l'empreinte du descripteur OVF."""
    mf_names = [n for n in members if n.lower().endswith(".mf")]
    if not mf_names:
        report.add("ova.manifest", CheckLevel.WARNING,
                   "OVA sans manifeste (.mf) : l'intégrité des fichiers ne peut pas être vérifiée.")
        return {}
    manifest = parse_manifest(_read_text_member(archive, members[mf_names[0]]).decode("utf-8", "replace"))
    expected = manifest.get(ovf_name)
    if expected and hashlib.new(expected[0], ovf_bytes).hexdigest() != expected[1]:
        raise ArchiveError("Empreinte du descripteur OVF différente du manifeste : archive altérée.")
    report.add("ova.manifest", CheckLevel.OK, "Manifeste OVF présent, descripteur conforme.")
    return manifest


# ══════════════════════════════════════════════
#  vzdump (VMA)
# ══════════════════════════════════════════════

VMA_MAGIC = b"VMA\0"
VMA_EXTENT_MAGIC = b"VMAE"
VMA_HEADER_FIXED_SIZE = 12288           # sizeof(VmaHeader) hors table de blobs
VMA_EXTENT_HEADER_SIZE = 512
VMA_BLOCK_SIZE = 4096
VMA_CLUSTER_SIZE = 65536
VMA_BLOCKS_PER_EXTENT = 59
VMA_MAX_DEVICES = 256
_VMA_MAX_HEADER_SIZE = 16 * 1024 * 1024
# Offsets dans l'en-tête VMA (entiers big-endian).
_VMA_OFF_MD5, _VMA_OFF_BLOB = 32, 48
_VMA_OFF_CONFIG_NAMES, _VMA_OFF_CONFIG_DATA, _VMA_OFF_DEVINFO = 2044, 3068, 4096
# Périphériques auxiliaires d'une VM Proxmox (jamais le disque de démarrage).
_VMA_AUX_DEVICES = ("efidisk", "tpmstate", "cloudinit")
_PVE_DISK_KEY_RE = re.compile(r"^(scsi|virtio|sata|ide)\d+$")


@dataclass
class VmaHeader:
    """En-tête d'une archive VMA."""
    uuid: bytes
    header_size: int
    devices: dict[int, tuple[str, int]]  # dev_id → (nom, taille en octets)
    configs: dict[str, str]              # nom → contenu (qemu-server.conf, fw…)


def vma_compression(name: str) -> Optional[str]:
    """Compression d'une sauvegarde vzdump d'après son extension (zst, gz, lzo ou None)."""
    lowered = name.lower()
    for ext in ("zst", "gz", "lzo"):
        if lowered.endswith(f".vma.{ext}"):
            return ext
    return None


def _blob(header: bytes, blob_offset: int, ptr: int) -> bytes:
    """Lit une entrée de la table de blobs (longueur 16 bits little-endian + données)."""
    base = blob_offset + ptr
    if ptr == 0 or base + 2 > len(header):
        return b""
    size = header[base] | (header[base + 1] << 8)
    return header[base + 2: base + 2 + size]


def parse_vma_header(header: bytes, verify_md5: bool = True) -> VmaHeader:
    """
    Analyse l'en-tête complet d'une archive VMA.

    Args:
        header: `header_size` premiers octets (décompressés) de l'archive.
        verify_md5: vérifier l'empreinte MD5 de l'en-tête.

    Raises:
        ArchiveError: magic, version, taille ou empreinte invalides.
    """
    if len(header) < VMA_HEADER_FIXED_SIZE or header[:4] != VMA_MAGIC:
        raise ArchiveError("Signature VMA absente : le fichier n'est pas une sauvegarde vzdump de VM.")
    version, = struct.unpack_from(">I", header, 4)
    if version != 1:
        raise ArchiveError(f"Version VMA {version} non supportée.")
    blob_offset, blob_size, header_size = struct.unpack_from(">III", header, _VMA_OFF_BLOB)
    if not (VMA_HEADER_FIXED_SIZE <= header_size <= _VMA_MAX_HEADER_SIZE) or len(header) < header_size \
            or blob_offset + blob_size > header_size:
        raise ArchiveError("En-tête VMA tronqué ou incohérent.")
    header = header[:header_size]
    if verify_md5:
        zeroed = header[:_VMA_OFF_MD5] + b"\0" * 16 + header[_VMA_OFF_MD5 + 16:]
        if hashlib.md5(zeroed, usedforsecurity=False).digest() != header[_VMA_OFF_MD5:_VMA_OFF_MD5 + 16]:
            raise ArchiveError("Empreinte MD5 de l'en-tête VMA invalide : sauvegarde corrompue.")

    configs = {}
    for index in range(VMA_MAX_DEVICES):
        name_ptr, = struct.unpack_from(">I", header, _VMA_OFF_CONFIG_NAMES + 4 * index)
        data_ptr, = struct.unpack_from(">I", header, _VMA_OFF_CONFIG_DATA + 4 * index)
        if name_ptr:
            name = _blob(header, blob_offset, name_ptr).rstrip(b"\0").decode("utf-8", "replace")
            configs[name] = _blob(header, blob_offset, data_ptr).decode("utf-8", "replace")

    devices = {}
    for dev_id in range(1, VMA_MAX_DEVICES):
        name_ptr, _, size = struct.unpack_from(">IIQ", header, _VMA_OFF_DEVINFO + 32 * dev_id)
        if name_ptr:
            name = _blob(header, blob_offset, name_ptr).rstrip(b"\0").decode("utf-8", "replace")
            devices[dev_id] = (name, size)
    return VmaHeader(uuid=header[8:24], header_size=header_size, devices=devices, configs=configs)


def parse_qemu_server_conf(text: str) -> dict:
    """
    Analyse la section principale d'un `qemu-server.conf` Proxmox
    (les sections de snapshots `[nom]` sont ignorées).

    Returns:
        dict {clé: valeur}.
    """
    conf = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            break
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        conf[key.strip()] = value.strip()
    return conf


def _boot_device_key(conf: dict) -> Optional[str]:
    """Clé du disque de démarrage (`scsi0`…) d'après `boot:` / `bootdisk:`."""
    boot = conf.get("boot", "")
    if boot.startswith("order="):
        for key in boot[len("order="):].split(";"):
            if _PVE_DISK_KEY_RE.match(key) and "media=cdrom" not in conf.get(key, ""):
                return key
    bootdisk = conf.get("bootdisk")
    if bootdisk and _PVE_DISK_KEY_RE.match(bootdisk):
        return bootdisk
    return None


def select_vma_device(header: VmaHeader, conf: dict) -> tuple[int, str, int]:
    """
    Choisit le disque de démarrage parmi les périphériques de la sauvegarde.

    Returns:
        (dev_id, nom, taille).

    Raises:
        ArchiveError: aucun disque exploitable.
    """
    by_name = {name: (dev_id, name, size) for dev_id, (name, size) in header.devices.items()}
    key = _boot_device_key(conf)
    if key and f"drive-{key}" in by_name:
        return by_name[f"drive-{key}"]
    for dev_id in sorted(header.devices):
        name, size = header.devices[dev_id]
        if not any(aux in name for aux in _VMA_AUX_DEVICES):
            return dev_id, name, size
    raise ArchiveError("La sauvegarde vzdump ne contient aucun disque de VM.")


def _summary_from_vma(header: VmaHeader, boot: tuple[int, str, int]) -> ArchiveSummary:
    """Construit le résumé d'archive à partir de l'en-tête VMA et de la configuration."""
    conf = parse_qemu_server_conf(header.configs.get("qemu-server.conf", ""))
    bios = conf.get("bios")
    cores, sockets = (int(v) if v.isdigit() else 1 for v in (conf.get("cores", "1"), conf.get("sockets", "1")))
    memory = conf.get("memory", "").split(",")[0]
    key = boot[1].removeprefix("drive-")
    controller = conf.get("scsihw") if key.startswith("scsi") else re.sub(r"\d+$", "", key)
    return ArchiveSummary(
        format=SourceFormat.VZDUMP,
        vm_name=conf.get("name"),
        guest_os=conf.get("ostype"),
        os_type=_os_family(conf.get("ostype")),
        firmware=(FirmwareType.UEFI if bios == "ovmf" else FirmwareType.BIOS) if conf else None,
        memory_mb=int(memory) if memory.isdigit() else None,
        cpus=cores * sockets if conf else None,
        boot_disk=boot[1],
        boot_disk_size_bytes=boot[2],
        controller=controller,
        other_disks=[name for dev_id, (name, _) in sorted(header.devices.items())
                     if dev_id != boot[0] and not any(a in name for a in _VMA_AUX_DEVICES)],
    )


def decompress_head(data: bytes, compression: Optional[str]) -> Optional[bytes]:
    """
    Décompresse le début d'une sauvegarde (pré-vol) ; None si impossible (lzo).
    """
    if compression is None:
        return data
    try:
        if compression == "gz":
            return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data)
        if compression == "zst":
            import zstandard
            return zstandard.ZstdDecompressor().decompressobj().decompress(data)
    except Exception:  # noqa: BLE001 — en-tête illisible : signalé par l'appelant
        return b""
    return None


def inspect_vma_head(data: bytes, filename: str, report: CompatibilityReport) -> None:
    """Pré-vol d'une sauvegarde vzdump : signature et en-tête VMA (si présent dans l'extrait)."""
    head = decompress_head(data, vma_compression(filename))
    if head is None:
        report.add("vzdump.preflight", CheckLevel.INFO,
                   "Compression lzo : en-tête VMA vérifié après téléchargement.")
        return
    if head[:4] != VMA_MAGIC:
        report.add("format.signature", CheckLevel.ERROR,
                   "Signature VMA absente : le fichier n'est pas une sauvegarde vzdump de VM "
                   "(sauvegarde de conteneur LXC, format PBS ou compression inattendue ?).")
        return
    report.add("format.signature", CheckLevel.OK, "Sauvegarde vzdump (VMA) reconnue.")
    if len(head) < VMA_HEADER_FIXED_SIZE:
        return
    header_size, = struct.unpack_from(">I", head, _VMA_OFF_BLOB + 8)
    if len(head) < header_size:
        return
    try:
        header = parse_vma_header(head)
        boot = select_vma_device(header, parse_qemu_server_conf(header.configs.get("qemu-server.conf", "")))
    except ArchiveError as exc:
        report.add("vzdump.header", CheckLevel.ERROR, str(exc))
        return
    report.archive = _summary_from_vma(header, boot)
    report.virtual_size_bytes = boot[2]


@contextlib.contextmanager
def _open_vma_stream(path: str, compression: Optional[str]) -> Iterator[BinaryIO]:
    """Ouvre une sauvegarde VMA en flux décompressé (zstd, gzip, lzo ou brut)."""
    if compression == "lzo":
        if shutil.which("lzop") is None:
            raise ArchiveError("Décompression lzo impossible : installer lzop.")
        proc = subprocess.Popen(["lzop", "-dc", "--", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            yield proc.stdout
        finally:
            proc.stdout.close()
            stderr = proc.stderr.read().decode("utf-8", "replace")
            proc.stderr.close()
            if proc.wait() not in (0, -13):  # -13 : SIGPIPE si on cesse de lire
                raise ArchiveError(f"Décompression lzo échouée : {stderr.strip()}")
        return
    with open(path, "rb") as raw:
        if compression == "gz":
            with gzip.GzipFile(fileobj=raw) as stream:
                yield stream
        elif compression == "zst":
            import zstandard
            with zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True, closefd=False) as stream:
                yield stream
        else:
            yield raw


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    """Lit exactement `size` octets (moins uniquement en fin de flux)."""
    chunks, remaining = [], size
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _write_extent(data: bytes, blockinfos: tuple, target: int, out, device_size: int) -> int:
    """
    Écrit les blocs non nuls du périphérique `target` contenus dans un extent.

    Returns:
        Nombre d'octets de données écrits.
    """
    position, written = 0, 0
    zero_block = b"\0" * VMA_BLOCK_SIZE
    for info in blockinfos:
        dev_id = (info >> 32) & 0xFF
        if dev_id == 0:
            continue
        mask, cluster = (info >> 48) & 0xFFFF, info & 0xFFFFFFFF
        for index in range(16):
            if not mask & (1 << index):
                continue
            block = data[position:position + VMA_BLOCK_SIZE]
            position += VMA_BLOCK_SIZE
            offset = cluster * VMA_CLUSTER_SIZE + index * VMA_BLOCK_SIZE
            if dev_id != target or block == zero_block or offset >= device_size:
                continue
            out.seek(offset)
            out.write(block[: device_size - offset])
            written += min(VMA_BLOCK_SIZE, device_size - offset)
    if position != len(data):
        raise ArchiveError("Extent VMA incohérent (nombre de blocs ≠ masques).")
    return written


def extract_vma(archive_path: str, filename: str, work_dir: str, report: CompatibilityReport) -> ExtractedDisk:
    """
    Extrait le disque de démarrage d'une sauvegarde vzdump (VMA) en disque brut creux.

    Chaque extent est vérifié (magic, UUID de l'archive, MD5) ; le disque est
    reconstruit à partir des seuls blocs présents.

    Raises:
        ArchiveError: sauvegarde corrompue, tronquée ou sans disque.
    """
    with _open_vma_stream(archive_path, vma_compression(filename)) as stream:
        head = _read_exact(stream, VMA_HEADER_FIXED_SIZE)
        if len(head) < VMA_HEADER_FIXED_SIZE or head[:4] != VMA_MAGIC:
            raise ArchiveError("Signature VMA absente : le fichier n'est pas une sauvegarde vzdump de VM.")
        header_size, = struct.unpack_from(">I", head, _VMA_OFF_BLOB + 8)
        if header_size > _VMA_MAX_HEADER_SIZE:
            raise ArchiveError("En-tête VMA anormalement volumineux.")
        header = parse_vma_header(head + _read_exact(stream, max(0, header_size - len(head))))
        conf = parse_qemu_server_conf(header.configs.get("qemu-server.conf", ""))
        if not conf:
            report.add("vzdump.config", CheckLevel.WARNING,
                       "Configuration qemu-server.conf absente : OS et firmware non déterminés.")
        boot = select_vma_device(header, conf)
        summary = _summary_from_vma(header, boot)
        report.archive = summary

        dest = os.path.join(work_dir, f"{_safe_basename(boot[1])}.raw")
        written, extents = _extract_vma_extents(stream, header, boot, dest)

    report.add("vzdump.extents", CheckLevel.OK,
               f"{extents} extent(s) VMA vérifié(s) (MD5) — {written // (1024 * 1024)} Mo de données "
               f"restaurées pour « {boot[1]} ».")
    if written == 0:
        report.add("vzdump.empty", CheckLevel.WARNING, f"Le disque « {boot[1]} » ne contient aucune donnée.")
    _report_extraction(summary, report)
    return ExtractedDisk(path=dest, format=SourceFormat.RAW, summary=summary)


def _extract_vma_extents(stream: BinaryIO, header: VmaHeader, boot: tuple, dest: str) -> tuple[int, int]:
    """Lit et vérifie tous les extents ; écrit le disque ciblé. Retourne (octets, extents)."""
    target, _, device_size = boot
    written = extents = 0
    with open(dest, "wb") as out:
        out.truncate(device_size)  # fichier creux à la taille du disque
        while True:
            extent_header = _read_exact(stream, VMA_EXTENT_HEADER_SIZE)
            if not extent_header:
                break
            if len(extent_header) < VMA_EXTENT_HEADER_SIZE or extent_header[:4] != VMA_EXTENT_MAGIC:
                raise ArchiveError("Extent VMA invalide ou sauvegarde tronquée.")
            block_count, = struct.unpack_from(">H", extent_header, 6)
            if extent_header[8:24] != header.uuid:
                raise ArchiveError("Extent VMA appartenant à une autre sauvegarde (UUID différent).")
            data = _read_exact(stream, block_count * VMA_BLOCK_SIZE)
            if len(data) != block_count * VMA_BLOCK_SIZE:
                raise ArchiveError("Sauvegarde vzdump tronquée (extent incomplet).")
            digest = hashlib.md5(extent_header[:24] + b"\0" * 16 + extent_header[40:], usedforsecurity=False)
            digest.update(data)
            if digest.digest() != extent_header[24:40]:
                raise ArchiveError(f"Empreinte MD5 de l'extent n°{extents + 1} invalide : sauvegarde corrompue.")
            blockinfos = struct.unpack_from(f">{VMA_BLOCKS_PER_EXTENT}Q", extent_header, 40)
            written += _write_extent(data, blockinfos, target, out, device_size)
            extents += 1
    return written, extents


# ══════════════════════════════════════════════
#  Point d'entrée & garde-fous de compatibilité
# ══════════════════════════════════════════════

def inspect_archive_head(data: bytes, filename: str, fmt: SourceFormat, report: CompatibilityReport) -> None:
    """Pré-vol d'une archive (OVA ou vzdump) sur ses premiers octets."""
    report.source_format = fmt
    if fmt == SourceFormat.OVA:
        inspect_ova_head(data, report)
    else:
        inspect_vma_head(data, filename, report)


def extract_archive(
    archive_path: str, filename: str, fmt: SourceFormat, work_dir: str, report: CompatibilityReport,
) -> ExtractedDisk:
    """
    Extrait le disque de démarrage d'une archive OVA ou vzdump.

    Les erreurs `ArchiveError` sont ajoutées au rapport (niveau ERROR) puis propagées.
    """
    try:
        if fmt == SourceFormat.OVA:
            return extract_ova(archive_path, work_dir, report)
        return extract_vma(archive_path, filename, work_dir, report)
    except ArchiveError as exc:
        if not report.errors:
            report.add(f"{fmt.value}.extract", CheckLevel.ERROR, str(exc))
        raise


def _report_extraction(summary: ArchiveSummary, report: CompatibilityReport) -> None:
    """Contrôles informatifs communs après extraction."""
    label = "OVA" if summary.format == SourceFormat.OVA else "vzdump"
    report.add(f"{summary.format.value}.extract", CheckLevel.OK,
               f"Disque de démarrage « {summary.boot_disk} » extrait de l'archive {label}.")
    if summary.other_disks:
        report.add("archive.other_disks", CheckLevel.WARNING,
                   f"{len(summary.other_disks)} disque(s) supplémentaire(s) non migré(s) "
                   f"({', '.join(summary.other_disks)}) : à importer séparément "
                   "(volumes Block Storage OVHcloud).")


def apply_vm_hints(
    summary: ArchiveSummary, os_type: OSType, requested: FirmwareType, report: CompatibilityReport,
) -> FirmwareType:
    """
    Confronte la configuration de la VM d'origine aux options de migration.

    - OS déclaré ≠ OS choisi → avertissement (propriétés Glance / pilotes) ;
    - firmware `auto` → firmware déclaré par la VM (plus fiable que l'analyse
      de la table de partitions) ;
    - rappel du dimensionnement d'origine (vCPU / RAM) pour le choix du flavor.

    Returns:
        Le firmware à demander à l'analyse de démarrage.
    """
    if summary.os_type and summary.os_type != os_type:
        report.add("archive.os_type", CheckLevel.WARNING,
                   f"La VM d'origine déclare un OS {summary.os_type.value} ({summary.guest_os}) "
                   f"alors que « {os_type.value} » est sélectionné : propriétés Glance à vérifier.")
    sizing = [f"{summary.cpus} vCPU" if summary.cpus else "", f"{summary.memory_mb} Mo RAM" if summary.memory_mb else ""]
    if any(sizing):
        report.add("archive.sizing", CheckLevel.INFO,
                   f"VM d'origine : {', '.join(s for s in sizing if s)} — choisissez un flavor OVHcloud équivalent.")
    if requested == FirmwareType.AUTO and summary.firmware:
        report.add("archive.firmware", CheckLevel.INFO,
                   f"Firmware {summary.firmware.value.upper()} lu dans la configuration de la VM.")
        return summary.firmware
    return requested


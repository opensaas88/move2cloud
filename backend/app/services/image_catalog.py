"""
Catalogue d'images disque — exploration des buckets Object Storage à la
recherche d'images **VMware** (.vmdk) ou **Proxmox / KVM** (.qcow2) migrables
vers OVHcloud Public Cloud.

La classification repose sur le nom de l'objet (aucune lecture de contenu) :

  - `.vmdk`  → plateforme VMware. Les fichiers annexes d'un disque ESXi
    (`-flat`, `-delta`, `-sesparse`, `-ctk`, `-s001`…) ne sont pas des disques
    autonomes : ils sont listés mais marqués non migrables, avec la raison.
  - `.qcow2` → Proxmox si le nom suit la convention Proxmox VE
    (`vm-<vmid>-disk-<n>`, `base-<vmid>-disk-<n>`, arborescence `images/<vmid>/`),
    sinon KVM générique.
  - `.ova` → archive VMware (le disque de démarrage est extrait) ; un `.ovf`
    seul est signalé non migrable.
  - `.vma[.zst|.gz|.lzo]` → sauvegarde vzdump Proxmox (n° de VM déduit de
    `vzdump-qemu-<vmid>-…`) ; les sauvegardes de conteneurs LXC
    (`vzdump-lxc-…tar.*`) sont signalées non migrables.

Le contenu réel est vérifié plus tard (pré-vérification / pipeline) par
`disk_inspection`.

Example:
    >>> classify_disk_image("pve/images/101/vm-101-disk-0.qcow2").platform
    'proxmox'
"""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Optional

from app.models.schemas import S3Credentials, SourceFormat, SourcePlatform, validate_bucket_name
from app.services import s3_service

# Fichiers annexes d'un disque VMware (non autonomes) → raison affichée.
_VMWARE_SIDECARS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"-flat\.vmdk$", re.I),
     "Extent de données brutes (-flat) : migrer le descripteur exporté en OVF/OVA."),
    (re.compile(r"-(delta|sesparse)\.vmdk$", re.I),
     "Delta de snapshot : consolider les snapshots avant export."),
    (re.compile(r"-0{3}\d{3}\.vmdk$", re.I),
     "Disque de snapshot (-000001) : consolider les snapshots avant export."),
    (re.compile(r"-ctk\.vmdk$", re.I),
     "Fichier de suivi des blocs modifiés (CBT), pas un disque."),
    (re.compile(r"-s\d{3}\.vmdk$", re.I),
     "Extent d'un disque découpé (twoGbMaxExtent) : exporter en fichier unique."),
]

# Convention de nommage Proxmox VE (stockage « directory » / NFS / CIFS).
_PROXMOX_NAME_RE = re.compile(r"^(vm|base)-(\d+)-disk-\d+$", re.I)
_PROXMOX_PATH_RE = re.compile(r"(^|/)images/(\d+)/[^/]+$", re.I)

# Sauvegarde vzdump : vzdump-<qemu|lxc>-<vmid>-<date>.<vma|tar>[.zst|.gz|.lzo]
_VZDUMP_RE = re.compile(r"^vzdump-(?P<kind>qemu|lxc)-(?P<vmid>\d+)-.*\.(vma|tar)(\.(zst|gz|lzo))?$")
# Longueur max d'un préfixe de navigation (clé S3 : 1024 octets).
MAX_PREFIX_LENGTH = 1024


@dataclass
class DiskImageInfo:
    """
    Description d'un objet disque trouvé dans un bucket.

    Attributes:
        format: format source (vmdk / qcow2).
        platform: plateforme d'origine supposée.
        vm_id: identifiant de VM Proxmox déduit du nom, le cas échéant.
        migratable: False pour un fichier annexe non autonome.
        reason: explication lorsque `migratable` est False.
    """
    format: SourceFormat
    platform: SourcePlatform
    vm_id: Optional[str] = None
    migratable: bool = True
    reason: Optional[str] = None


def classify_disk_image(key: str) -> Optional[DiskImageInfo]:
    """
    Classe un objet S3 d'après son nom.

    Args:
        key: clé de l'objet.

    Returns:
        `DiskImageInfo`, ou None si l'objet n'est pas une image supportée.
    """
    path = PurePosixPath(key)
    suffix = path.suffix.lower()
    if suffix == ".vmdk":
        for pattern, reason in _VMWARE_SIDECARS:
            if pattern.search(path.name):
                return DiskImageInfo(SourceFormat.VMDK, SourcePlatform.VMWARE, migratable=False, reason=reason)
        return DiskImageInfo(SourceFormat.VMDK, SourcePlatform.VMWARE)
    if suffix == ".qcow2":
        name_match = _PROXMOX_NAME_RE.match(path.stem)
        path_match = _PROXMOX_PATH_RE.search(key)
        if name_match or path_match:
            vm_id = name_match.group(2) if name_match else path_match.group(2)
            return DiskImageInfo(SourceFormat.QCOW2, SourcePlatform.PROXMOX, vm_id=vm_id)
        return DiskImageInfo(SourceFormat.QCOW2, SourcePlatform.KVM)
    return _classify_archive(key, path.name.lower())


def _classify_archive(key: str, lowered: str) -> Optional[DiskImageInfo]:
    """Archives de VM : OVA (VMware), sauvegardes vzdump (Proxmox), fichiers voisins non migrables."""
    if lowered.endswith(".ova"):
        return DiskImageInfo(SourceFormat.OVA, SourcePlatform.VMWARE)
    if lowered.endswith(".ovf"):
        return DiskImageInfo(SourceFormat.OVA, SourcePlatform.VMWARE, migratable=False,
                             reason="Descripteur OVF seul : migrer l'archive .ova (ou les disques .vmdk exportés).")
    vzdump = _VZDUMP_RE.match(lowered)
    if vzdump and vzdump.group("kind") == "lxc":
        return DiskImageInfo(SourceFormat.VZDUMP, SourcePlatform.PROXMOX, vm_id=vzdump.group("vmid"),
                             migratable=False,
                             reason="Sauvegarde de conteneur LXC : pas une machine virtuelle, non migrable en instance.")
    if lowered.endswith((".vma", ".vma.zst", ".vma.gz", ".vma.lzo")):
        return DiskImageInfo(SourceFormat.VZDUMP, SourcePlatform.PROXMOX,
                             vm_id=vzdump.group("vmid") if vzdump else None)
    return None


def validate_prefix(prefix: str) -> str:
    """
    Valide un préfixe de navigation (dossier S3).

    Raises:
        ValueError: préfixe trop long ou contenant des caractères de contrôle.
    """
    if len(prefix) > MAX_PREFIX_LENGTH or re.search(r"[\x00-\x1f\x7f]", prefix):
        raise ValueError("Préfixe invalide.")
    return prefix


def creds_for_bucket(creds: S3Credentials, bucket: Optional[str]) -> S3Credentials:
    """
    Retourne les credentials du profil, ciblant `bucket` (même compte S3).

    Args:
        creds: credentials du profil (bucket configuré par défaut).
        bucket: bucket à cibler ; None ou vide = bucket configuré.
    """
    if not bucket or bucket == creds.bucket_name:
        return creds
    return creds.model_copy(update={"bucket_name": validate_bucket_name(bucket)})


def list_buckets(creds: S3Credentials) -> list[dict]:
    """
    Liste les buckets accessibles avec les credentials du profil.

    Le bucket configuré est toujours présent (même si les droits ne
    permettent pas `ListBuckets`) et marqué `configured`.
    """
    names = s3_service.list_buckets(creds)
    if creds.bucket_name not in names:
        names.insert(0, creds.bucket_name)
    return [{"name": name, "configured": name == creds.bucket_name} for name in names]


def browse(
    creds: S3Credentials,
    bucket: Optional[str] = None,
    prefix: str = "",
    recursive: bool = False,
    continuation_token: Optional[str] = None,
    max_keys: int = 1000,
) -> dict:
    """
    Parcourt un bucket : sous-dossiers du préfixe et images disque trouvées.

    Args:
        creds: credentials du profil actif.
        bucket: bucket à explorer (défaut : bucket configuré).
        prefix: dossier courant (ex. `exports/esxi/`).
        recursive: True = recherche dans toute l'arborescence sous `prefix`
            (pas de regroupement en dossiers).
        continuation_token: jeton de la page suivante (résultat précédent).
        max_keys: nombre max d'objets S3 examinés par page (1-1000).

    Returns:
        dict {bucket, prefix, recursive, folders, images, next_token, truncated}.
    """
    target = creds_for_bucket(creds, bucket)
    validate_prefix(prefix)
    page = s3_service.list_objects_page(
        target, prefix=prefix, delimiter=None if recursive else "/",
        continuation_token=continuation_token, max_keys=max_keys,
    )

    images = []
    for obj in page["objects"]:
        info = classify_disk_image(obj["key"])
        if info is None:
            continue
        images.append({
            **obj,
            "name": PurePosixPath(obj["key"]).name,
            "format": info.format.value,
            "platform": info.platform.value,
            "vm_id": info.vm_id,
            "migratable": info.migratable,
            "reason": info.reason,
        })

    return {
        "bucket": target.bucket_name,
        "prefix": prefix,
        "recursive": recursive,
        "folders": page["folders"],
        "images": images,
        "next_token": page["next_token"],
        "truncated": page["next_token"] is not None,
    }
